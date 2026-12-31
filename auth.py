"""Server-side authentication primitives for the APAAR-Connect Flask app."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash


AUTH_TABLES = frozenset({"auth_users", "server_sessions", "auth_audit_events"})
SESSION_COOKIE = "apaar_session"
CSRF_COOKIE = "apaar_csrf"
SESSION_LIFETIME = timedelta(hours=8)
MIN_PASSWORD_LENGTH = 12


class AuthSchemaError(RuntimeError):
    """Raised when authentication tables are absent or only partly installed."""


def auth_schema_installed(connection: sqlite3.Connection) -> bool:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    present = tables & AUTH_TABLES
    if not present:
        return False
    if present != AUTH_TABLES:
        missing = ", ".join(sorted(AUTH_TABLES - present))
        raise AuthSchemaError(f"Authentication schema is incomplete; missing: {missing}")

    required_columns = {
        "auth_users": {"user_id", "username", "email", "display_name", "role", "password_hash", "institution_id", "is_active"},
        "server_sessions": {"session_token_hash", "csrf_token_hash", "user_id", "expires_at", "revoked_at"},
        "auth_audit_events": {"event_id", "user_id", "username", "event_type", "created_at"},
    }
    for table, expected in required_columns.items():
        actual = {
            row[1] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if not expected.issubset(actual):
            raise AuthSchemaError(f"Authentication table {table} has an unexpected layout.")
    return True


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    return generate_password_hash(password, method="scrypt")


def provision_user(
    connection: sqlite3.Connection,
    *,
    username: str,
    email: str,
    display_name: str,
    role: str,
    password: str,
    institution_id: str | None = None,
) -> str:
    username = username.strip()
    email = email.strip().lower()
    display_name = display_name.strip()
    role = role.strip().upper()
    if role not in {"GOVERNMENT_ADMIN", "COLLEGE_ADMIN"}:
        raise ValueError("Role must be GOVERNMENT_ADMIN or COLLEGE_ADMIN.")
    if not username or not email or not display_name:
        raise ValueError("Username, email, and display name are required.")
    if role == "COLLEGE_ADMIN":
        if not institution_id:
            raise ValueError("College Admin requires an institution assignment.")
        if connection.execute(
            "SELECT 1 FROM institutions WHERE institution_id = ?",
            (institution_id,),
        ).fetchone() is None:
            raise ValueError("The assigned institution does not exist.")
    elif institution_id is not None:
        raise ValueError("Government Admin must not have an institution assignment.")

    user_id = "USR-" + uuid.uuid4().hex.upper()
    connection.execute(
        """
        INSERT INTO auth_users
            (user_id, username, email, display_name, role, password_hash, institution_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id, username, email, display_name, role,
            hash_password(password), institution_id,
        ),
    )
    return user_id


def authenticate_user(
    connection: sqlite3.Connection,
    identifier: str,
    password: str,
) -> dict | None:
    """Return an active user after verifying a username/email and password."""
    if not isinstance(identifier, str) or not isinstance(password, str):
        return None
    identifier = identifier.strip()
    if not identifier or not password:
        return None
    row = connection.execute(
        """
        SELECT user_id, username, email, display_name, role, institution_id,
               is_active, password_hash
        FROM auth_users
        WHERE (username = ? COLLATE NOCASE OR email = ? COLLATE NOCASE)
          AND is_active = 1
        """,
        (identifier, identifier),
    ).fetchone()
    if row is None or not verify_password(row["password_hash"], password):
        return None
    user = dict(row)
    user.pop("password_hash", None)
    return user


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_session(connection: sqlite3.Connection, user_id: str) -> tuple[str, str, str]:
    user = connection.execute(
        "SELECT is_active FROM auth_users WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if user is None or not user["is_active"]:
        raise ValueError("An active user account is required to start a session.")
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + SESSION_LIFETIME).isoformat(timespec="seconds")
    connection.execute(
        """
        INSERT INTO server_sessions
            (session_token_hash, csrf_token_hash, user_id, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (_digest(session_token), _digest(csrf_token), user_id, expires_at),
    )
    return session_token, csrf_token, expires_at


def resolve_session(connection: sqlite3.Connection, session_token: str | None) -> dict | None:
    if not session_token:
        return None
    session_hash = _digest(session_token)
    row = connection.execute(
        """
        SELECT u.user_id, u.username, u.email, u.display_name, u.role,
               u.institution_id, u.is_active, s.csrf_token_hash, s.expires_at
        FROM server_sessions AS s
        JOIN auth_users AS u ON u.user_id = s.user_id
        WHERE s.session_token_hash = ? AND s.revoked_at IS NULL
        """,
        (session_hash,),
    ).fetchone()
    if row is None:
        return None
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
    except (TypeError, ValueError):
        expires_at = None
    if expires_at is None or expires_at.tzinfo is None or expires_at.utcoffset() is None:
        connection.execute(
            "UPDATE server_sessions SET revoked_at = CURRENT_TIMESTAMP "
            "WHERE session_token_hash = ? AND revoked_at IS NULL",
            (session_hash,),
        )
        return None
    if not row["is_active"] or expires_at <= datetime.now(timezone.utc):
        connection.execute(
            "UPDATE server_sessions SET revoked_at = CURRENT_TIMESTAMP "
            "WHERE session_token_hash = ? AND revoked_at IS NULL",
            (session_hash,),
        )
        return None
    return dict(row)


def valid_csrf_token(session: dict, header_token: str | None, cookie_token: str | None) -> bool:
    if not header_token or not cookie_token:
        return False
    if not hmac.compare_digest(header_token, cookie_token):
        return False
    return hmac.compare_digest(_digest(header_token), session["csrf_token_hash"])


def ensure_csrf_token(
    connection: sqlite3.Connection,
    session_token: str,
    existing_token: str | None,
) -> str:
    """Return the session's current CSRF token or rotate it when unavailable."""
    session_hash = _digest(session_token)
    row = connection.execute(
        """
        SELECT csrf_token_hash FROM server_sessions
        WHERE session_token_hash = ? AND revoked_at IS NULL
        """,
        (session_hash,),
    ).fetchone()
    if row is None:
        raise ValueError("An active session is required for a CSRF token.")
    if existing_token and hmac.compare_digest(_digest(existing_token), row["csrf_token_hash"]):
        return existing_token
    csrf_token = secrets.token_urlsafe(32)
    connection.execute(
        "UPDATE server_sessions SET csrf_token_hash = ? WHERE session_token_hash = ?",
        (_digest(csrf_token), session_hash),
    )
    return csrf_token


def revoke_session(connection: sqlite3.Connection, session_token: str | None) -> None:
    if not session_token:
        return
    connection.execute(
        "UPDATE server_sessions SET revoked_at = CURRENT_TIMESTAMP "
        "WHERE session_token_hash = ? AND revoked_at IS NULL",
        (_digest(session_token),),
    )


def record_auth_event(
    connection: sqlite3.Connection,
    *,
    username: str,
    event_type: str,
    user_id: str | None = None,
) -> None:
    if event_type not in {"LOGIN_SUCCESS", "LOGIN_FAILURE", "LOGOUT", "SESSION_EXPIRED"}:
        raise ValueError("Unsupported authentication audit event.")
    connection.execute(
        """
        INSERT INTO auth_audit_events (event_id, user_id, username, event_type)
        VALUES (?, ?, ?, ?)
        """,
        ("AUTH-" + uuid.uuid4().hex.upper(), user_id, username[:255], event_type),
    )


def verify_password(stored_hash: str, password: str) -> bool:
    if not isinstance(stored_hash, str) or not isinstance(password, str):
        return False
    try:
        return check_password_hash(stored_hash, password)
    except (TypeError, ValueError):
        return False