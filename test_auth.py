"""Temporary-database tests for authentication primitives and admin provisioning."""

import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app as flask_app
from auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    authenticate_user,
    ensure_csrf_token,
    hash_password,
    issue_session,
    provision_user,
    resolve_session,
    revoke_session,
    valid_csrf_token,
    verify_password,
)
from database import connect_database, initialize_database
from migrate import apply_migrations
from provision_admin import validate_database_path


class AuthenticationFoundationTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_directory.name) / "apaar_connect_demo.sqlite3"
        initialize_database(self.database_path)
        apply_migrations(
            self.database_path,
            expected_database_path=self.database_path,
        )

    def tearDown(self):
        self.temp_directory.cleanup()

    def create_user(self, role="GOVERNMENT_ADMIN", institution_id=None):
        with closing(connect_database(self.database_path)) as connection:
            with connection:
                return provision_user(
                    connection,
                    username=f"{role.lower()}-user",
                    email=f"{role.lower()}@example.test",
                    display_name="Fictional Test Admin",
                    role=role,
                    password="A Fictional Password 2026!",
                    institution_id=institution_id,
                )

    def test_password_hashing_and_verification(self):
        password = "A Fictional Password 2026!"
        password_hash = hash_password(password)

        self.assertNotEqual(password_hash, password)
        self.assertTrue(password_hash.startswith("scrypt:"))
        self.assertTrue(verify_password(password_hash, password))
        self.assertFalse(verify_password(password_hash, "a different password"))
        self.assertFalse(verify_password("not-a-password-hash", password))
        with self.assertRaises(ValueError):
            hash_password("short")

    def test_successful_and_failed_login_verification(self):
        self.create_user()

        with closing(connect_database(self.database_path)) as connection:
            user = authenticate_user(connection, "GOVERNMENT_ADMIN@example.test", "A Fictional Password 2026!")
            self.assertIsNotNone(user)
            self.assertEqual(user["role"], "GOVERNMENT_ADMIN")
            self.assertIsNone(authenticate_user(connection, "government_admin-user", "wrong password"))
            self.assertIsNone(authenticate_user(connection, "missing@example.test", "wrong password"))

    def test_session_token_is_hashed_and_valid_until_expiry(self):
        user_id = self.create_user()
        with closing(connect_database(self.database_path)) as connection:
            session_token, csrf_token, _expires_at = issue_session(connection, user_id)
            stored = connection.execute(
                "SELECT session_token_hash, csrf_token_hash FROM server_sessions"
            ).fetchone()
            resolved = resolve_session(connection, session_token)
            connection.commit()

        self.assertEqual(stored[0], hashlib.sha256(session_token.encode()).hexdigest())
        self.assertNotEqual(stored[0], session_token)
        self.assertEqual(stored[1], hashlib.sha256(csrf_token.encode()).hexdigest())
        self.assertEqual(resolved["user_id"], user_id)

        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                "UPDATE server_sessions SET expires_at = ?",
                ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),),
            )
            connection.commit()
            self.assertIsNone(resolve_session(connection, session_token))
            revoked_at = connection.execute(
                "SELECT revoked_at FROM server_sessions"
            ).fetchone()[0]
        self.assertIsNotNone(revoked_at)

    def test_session_revoke_and_csrf_validation(self):
        user_id = self.create_user()
        with closing(connect_database(self.database_path)) as connection:
            session_token, csrf_token, _expires_at = issue_session(connection, user_id)
            session = resolve_session(connection, session_token)
            self.assertEqual(ensure_csrf_token(connection, session_token, csrf_token), csrf_token)
            replacement = ensure_csrf_token(connection, session_token, None)
            self.assertNotEqual(replacement, csrf_token)
            session = resolve_session(connection, session_token)
            self.assertTrue(valid_csrf_token(session, replacement, replacement))
            self.assertFalse(valid_csrf_token(session, csrf_token, csrf_token))
            self.assertFalse(valid_csrf_token(session, None, csrf_token))
            self.assertFalse(valid_csrf_token(session, csrf_token, None))
            self.assertFalse(valid_csrf_token(session, "wrong-token", "wrong-token"))
            self.assertFalse(valid_csrf_token(session, csrf_token, "different-cookie"))

            revoke_session(connection, session_token)
            connection.commit()
            self.assertIsNone(resolve_session(connection, session_token))

    def test_invalid_user_roles_and_institution_assignments_are_rejected(self):
        with closing(connect_database(self.database_path)) as connection:
            with self.assertRaises(ValueError):
                provision_user(
                    connection,
                    username="invalid-role",
                    email="invalid-role@example.test",
                    display_name="Invalid Role",
                    role="COLLEGE_ADMIN",
                    password="A Fictional Password 2026!",
                )
            with self.assertRaises(ValueError):
                provision_user(
                    connection,
                    username="missing-institution",
                    email="missing-institution@example.test",
                    display_name="Missing Institution",
                    role="COLLEGE_ADMIN",
                    password="A Fictional Password 2026!",
                    institution_id="NOT-REGISTERED",
                )
            with self.assertRaises(ValueError):
                provision_user(
                    connection,
                    username="gov-with-institution",
                    email="gov-with-institution@example.test",
                    display_name="Government Admin",
                    role="GOVERNMENT_ADMIN",
                    password="A Fictional Password 2026!",
                    institution_id="INST-DEMO-001",
                )
            college_admin_id = provision_user(
                connection,
                username="assigned-college-admin",
                email="college@example.test",
                display_name="College Admin",
                role="COLLEGE_ADMIN",
                password="A Fictional Password 2026!",
                institution_id="INST-DEMO-001",
            )
            self.assertTrue(college_admin_id.startswith("USR-"))
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO auth_users "
                    "(user_id, username, email, display_name, role, password_hash) "
                    "VALUES ('BAD-ROLE', 'bad-role', 'bad-role@example.test', 'Bad', "
                    "'UNRECOGNIZED', 'scrypt:32768:8:1$salt$hash')"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO auth_users "
                    "(user_id, username, email, display_name, role, password_hash, institution_id) "
                    "VALUES ('BAD-FK', 'bad-fk', 'bad-fk@example.test', 'Bad', "
                    "'COLLEGE_ADMIN', 'scrypt:32768:8:1$salt$hash', 'NOT-REGISTERED')"
                )

    def test_inactive_accounts_cannot_authenticate_or_start_sessions(self):
        user_id = self.create_user()
        with closing(connect_database(self.database_path)) as connection:
            connection.execute("UPDATE auth_users SET is_active = 0 WHERE user_id = ?", (user_id,))
            connection.commit()
            self.assertIsNone(
                authenticate_user(connection, "government_admin-user", "A Fictional Password 2026!")
            )
            with self.assertRaises(ValueError):
                issue_session(connection, user_id)

    def test_provisioning_refuses_database_outside_configured_path(self):
        other_path = Path(self.temp_directory.name) / "other.sqlite3"
        sqlite3.connect(other_path).close()

        self.assertEqual(
            validate_database_path(self.database_path, self.database_path),
            self.database_path.resolve(),
        )
        with self.assertRaisesRegex(ValueError, "configured project database"):
            validate_database_path(other_path, self.database_path)


class AuthenticationRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_directory.name)
        self.database_path = self.directory / "auth-routes.sqlite3"
        initialize_database(self.database_path)
        apply_migrations(
            self.database_path,
            expected_database_path=self.database_path,
        )
        self.original_database_path = flask_app.DATABASE_PATH
        self.original_testing = flask_app.app.config.get("TESTING", False)
        self.original_secure_cookie = flask_app.app.config.get("SESSION_COOKIE_SECURE", False)
        flask_app.DATABASE_PATH = self.database_path
        flask_app.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client = flask_app.app.test_client()
        with closing(connect_database(self.database_path)) as connection:
            with connection:
                self.user_id = provision_user(
                    connection,
                    username="route-admin",
                    email="route-admin@example.test",
                    display_name="Fictional Route Admin",
                    role="GOVERNMENT_ADMIN",
                    password="A Fictional Password 2026!",
                )

    def tearDown(self):
        flask_app.DATABASE_PATH = self.original_database_path
        flask_app.app.config["TESTING"] = self.original_testing
        flask_app.app.config["SESSION_COOKIE_SECURE"] = self.original_secure_cookie
        self.temp_directory.cleanup()

    def login(self, *, base_url="http://localhost", password="A Fictional Password 2026!"):
        return self.client.post(
            "/api/auth/login",
            base_url=base_url,
            json={"identifier": "route-admin@example.test", "password": password},
        )

    def test_login_sets_secure_session_and_readable_csrf_cookies_and_replaces_old_session(self):
        first_response = self.login()
        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(first_response.get_json()["user"]["role"], "GOVERNMENT_ADMIN")
        first_token = self.client.get_cookie(SESSION_COOKIE).value
        first_csrf = self.client.get_cookie(CSRF_COOKIE).value
        first_headers = first_response.headers.getlist("Set-Cookie")
        session_header = next(value for value in first_headers if value.startswith(f"{SESSION_COOKIE}="))
        csrf_header = next(value for value in first_headers if value.startswith(f"{CSRF_COOKIE}="))
        self.assertIn("HttpOnly", session_header)
        self.assertIn("SameSite=Lax", session_header)
        self.assertNotIn("Secure", session_header)
        self.assertIn("SameSite=Lax", csrf_header)
        self.assertNotIn("HttpOnly", csrf_header)

        second_response = self.login()
        self.assertEqual(second_response.status_code, 200)
        second_token = self.client.get_cookie(SESSION_COOKIE).value
        self.assertNotEqual(first_token, second_token)
        self.assertNotEqual(first_csrf, self.client.get_cookie(CSRF_COOKIE).value)
        with closing(connect_database(self.database_path)) as connection:
            old_session = connection.execute(
                "SELECT revoked_at FROM server_sessions WHERE session_token_hash = ?",
                (hashlib.sha256(first_token.encode()).hexdigest(),),
            ).fetchone()
            current_session = connection.execute(
                "SELECT revoked_at FROM server_sessions WHERE session_token_hash = ?",
                (hashlib.sha256(second_token.encode()).hexdigest(),),
            ).fetchone()
            events = connection.execute(
                "SELECT event_type FROM auth_audit_events ORDER BY created_at, rowid"
            ).fetchall()
        self.assertIsNotNone(old_session[0])
        self.assertIsNone(current_session[0])
        self.assertEqual([event[0] for event in events], ["LOGIN_SUCCESS", "LOGIN_SUCCESS"])

    def test_login_uses_secure_cookies_over_https(self):
        response = self.login(base_url="https://localhost")
        self.assertEqual(response.status_code, 200)
        cookie_headers = response.headers.getlist("Set-Cookie")
        session_header = next(value for value in cookie_headers if value.startswith(f"{SESSION_COOKIE}="))
        csrf_header = next(value for value in cookie_headers if value.startswith(f"{CSRF_COOKIE}="))
        self.assertIn("Secure", session_header)
        self.assertIn("Secure", csrf_header)

    def test_failed_login_is_generic_audited_and_does_not_issue_cookies(self):
        response = self.login(password="incorrect fictional password")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json(), {"error": "Invalid username/email or password."})
        self.assertNotIn("Set-Cookie", response.headers)
        with closing(connect_database(self.database_path)) as connection:
            event = connection.execute(
                "SELECT event_type, username FROM auth_audit_events"
            ).fetchone()
            session_count = connection.execute(
                "SELECT COUNT(*) FROM server_sessions"
            ).fetchone()[0]
        self.assertEqual(tuple(event), ("LOGIN_FAILURE", "route-admin@example.test"))
        self.assertEqual(session_count, 0)
        self.assertNotIn("incorrect fictional password", str(response.get_json()))

    def test_logout_requires_csrf_then_revokes_and_clears_cookies(self):
        self.assertEqual(self.login().status_code, 200)
        session_token = self.client.get_cookie(SESSION_COOKIE).value
        csrf_token = self.client.get_cookie(CSRF_COOKIE).value

        missing_csrf = self.client.post("/api/auth/logout")
        self.assertEqual(missing_csrf.status_code, 403)
        wrong_csrf = self.client.post(
            "/api/auth/logout", headers={"X-CSRF-Token": "wrong-token"}
        )
        self.assertEqual(wrong_csrf.status_code, 403)
        with closing(connect_database(self.database_path)) as connection:
            still_active = connection.execute(
                "SELECT revoked_at FROM server_sessions"
            ).fetchone()[0]
        self.assertIsNone(still_active)

        logout = self.client.post(
            "/api/auth/logout", headers={"X-CSRF-Token": csrf_token}
        )
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(logout.get_json(), {"status": "logged_out"})
        self.assertIsNone(self.client.get_cookie(SESSION_COOKIE))
        self.assertIsNone(self.client.get_cookie(CSRF_COOKIE))
        with closing(connect_database(self.database_path)) as connection:
            session = connection.execute(
                "SELECT revoked_at FROM server_sessions"
            ).fetchone()
            logout_event = connection.execute(
                "SELECT user_id, event_type FROM auth_audit_events "
                "WHERE event_type = 'LOGOUT'"
            ).fetchone()
        self.assertIsNotNone(session[0])
        self.assertEqual(tuple(logout_event), (self.user_id, "LOGOUT"))
        self.assertNotEqual(session_token, "")

    def test_login_and_logout_return_503_when_auth_schema_is_missing(self):
        unmigrated_path = self.directory / "unmigrated.sqlite3"
        initialize_database(unmigrated_path)
        flask_app.DATABASE_PATH = unmigrated_path

        login = self.login()
        self.assertEqual(login.status_code, 503)
        self.assertIn("schema is not installed", login.get_json()["error"])
        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 503)


if __name__ == "__main__":
    unittest.main()