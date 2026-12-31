"""Local API and existing frontend for the APAAR-Connect fictional demo."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge

from auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_LIFETIME,
    AuthSchemaError,
    authenticate_user,
    auth_schema_installed,
    ensure_csrf_token,
    issue_session,
    record_auth_event,
    resolve_session,
    revoke_session,
    valid_csrf_token,
)
from database import DEFAULT_DATABASE_PATH, connect_database


PROJECT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = Path(os.environ.get("APAAR_CONNECT_DATABASE", DEFAULT_DATABASE_PATH))
SIMULATED_ID_PATTERN = os.environ.get(
    "APAAR_CONNECT_SIMULATED_ID_PATTERN", r"SIM-AP-[0-9]{6}"
)
REQUIRED_COLUMNS = (
    "simulated_apaar_id",
    "institution",
    "programme",
    "academic_year",
    "enrolment_status",
    "enrolment_start_date",
    "enrolment_end_date",
    "seat_category",
)
OPTIONAL_COLUMNS = ()
ALLOWED_STATUSES = {"ACTIVE", "INACTIVE", "COMPLETED"}
ALLOWED_SEAT_CATEGORIES = {"REGULAR", "SUPERNUMERARY", "NRI", "OCI", "FN"}
AUTH_SCHEMA_UNAVAILABLE_MESSAGE = (
    "Authentication is unavailable because its database schema is not installed."
)
UPLOAD_TABLES = {
    "institutions",
    "demo_upload_batches",
    "csv_uploads",
    "csv_upload_rows",
    "csv_validation_results",
    "csv_imported_enrolments",
    "csv_import_batches",
    "admission_monitoring_settings",
}
FRONTEND_FILES = {
    "login.html",
    "index.html",
    "students.html",
    "validation.html",
    "corrections.html",
    "css/style.css",
    "js/auth.js",
    "js/data.js",
    "js/script.js",
    "government.html",
    "js/government.js",
}
CONFLICT_REVIEW_DECISIONS = {
    "Pending",
    "Clarification Requested",
    "Legitimate",
    "Confirmed Error",
}

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
logging.basicConfig(level=logging.INFO)


class UploadError(ValueError):
    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


def query_rows(sql: str, parameters: tuple = ()) -> list[dict]:
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        return [dict(row) for row in connection.execute(sql, parameters).fetchall()]


def _tables_available(connection: sqlite3.Connection, required: set[str]) -> bool:
    present = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return required.issubset(present)


def _parse_date(value: str) -> date | None:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _masked_identifier(value: str) -> str:
    normalized = value.strip()
    return f"…{normalized[-2:]}" if len(normalized) > 2 else "••••"


def _detect_duplicate_enrolments(connection: sqlite3.Connection) -> int:
    rows = connection.execute(
        """
        SELECT e.record_id, e.simulated_apaar_id, e.institution_id,
               i.institution_name, e.programme, e.academic_year,
               e.enrolment_start_date, e.enrolment_end_date, e.active_status
        FROM student_enrolments AS e
        JOIN institutions AS i ON i.institution_id = e.institution_id
        WHERE UPPER(TRIM(e.active_status)) = 'ACTIVE'
          AND e.simulated_apaar_id IS NOT NULL
          AND TRIM(e.simulated_apaar_id) <> ''
        ORDER BY e.record_id
        """
    ).fetchall()
    records_by_identifier: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        normalized_id = row["simulated_apaar_id"].strip().casefold()
        records_by_identifier.setdefault(normalized_id, []).append(row)

    existing_pairs = {
        frozenset((row["record_a_id"], row["record_b_id"]))
        for row in connection.execute(
            "SELECT record_a_id, record_b_id FROM conflict_alerts"
        ).fetchall()
    }
    inserted = 0
    for matches in records_by_identifier.values():
        for index, first in enumerate(matches):
            first_start = _parse_date(first["enrolment_start_date"] or "")
            if first_start is None:
                continue
            for second in matches[index + 1:]:
                if first["record_id"] == second["record_id"]:
                    continue
                if first["institution_id"] == second["institution_id"]:
                    continue
                second_start = _parse_date(second["enrolment_start_date"] or "")
                if second_start is None:
                    continue
                first_end = _parse_date(first["enrolment_end_date"] or "")
                second_end = _parse_date(second["enrolment_end_date"] or "")
                if first["enrolment_end_date"] and first_end is None:
                    continue
                if second["enrolment_end_date"] and second_end is None:
                    continue
                if first_end and first_end < second_start:
                    continue
                if second_end and second_end < first_start:
                    continue

                pair = frozenset((first["record_id"], second["record_id"]))
                if pair in existing_pairs:
                    continue
                record_a, record_b = sorted(
                    (first["record_id"], second["record_id"])
                )
                interval_a = (
                    f"{first['enrolment_start_date']} to "
                    f"{first['enrolment_end_date'] or 'open-ended'}"
                )
                interval_b = (
                    f"{second['enrolment_start_date']} to "
                    f"{second['enrolment_end_date'] or 'open-ended'}"
                )
                reason = (
                    "Potential cross-institution overlap: matching normalized simulated "
                    f"identifier {_masked_identifier(first['simulated_apaar_id'])}; "
                    f"{first['institution_name']} ({first['programme']}, {first['academic_year']}, "
                    f"{interval_a}) and {second['institution_name']} "
                    f"({second['programme']}, {second['academic_year']}, {interval_b}) "
                    "have overlapping active enrolment periods. This is a review alert, "
                    "not proof of fraud or misconduct."
                )
                alert_id = "ALERT-" + hashlib.sha256(
                    f"{record_a}\0{record_b}".encode("utf-8")
                ).hexdigest()[:24].upper()
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO conflict_alerts
                        (alert_id, record_a_id, record_b_id, alert_reason,
                         status, review_decision)
                    VALUES (?, ?, ?, ?, 'PENDING', 'Pending')
                    """,
                    (alert_id, record_a, record_b, reason),
                )
                if cursor.rowcount:
                    inserted += 1
                existing_pairs.add(pair)
    return inserted


def validate_csv_rows(
    headers: list[str],
    csv_rows: list[list[str]],
    institution_id: str,
    institution_aliases: dict[str, str],
    id_pattern: re.Pattern[str],
) -> tuple[list[dict], dict]:
    column_indexes = {header.strip().casefold(): index for index, header in enumerate(headers)}
    row_data = []
    id_rows: dict[str, list[int]] = {}

    for row_number, values in enumerate(csv_rows, start=2):
        if not values or all(not value.strip() for value in values):
            continue
        raw_values = {
            header: values[index] if index < len(values) else ""
            for index, header in enumerate(headers)
        }
        if len(values) > len(headers):
            raw_values["_extra_values"] = values[len(headers):]
        row_data.append({
            "row_number": row_number,
            "values": values,
            "raw_values": raw_values,
            "issues": [],
        })
        id_index = column_indexes.get("simulated_apaar_id")
        if id_index is not None and id_index < len(values):
            identifier = values[id_index].strip().casefold()
            if identifier:
                id_rows.setdefault(identifier, []).append(row_number)

    def add_issue(
        row: dict,
        field: str,
        issue: str,
        severity: str,
        explanation: str,
        suggested_correction: str = "",
    ) -> None:
        row["issues"].append({
            "row_number": row["row_number"],
            "field": field,
            "issue": issue,
            "severity": severity,
            "explanation": explanation,
            "suggested_correction": suggested_correction,
        })

    duplicate_rows: dict[int, list[int]] = {}
    for matching_rows in id_rows.values():
        if len(matching_rows) > 1:
            for row_number in matching_rows:
                duplicate_rows[row_number] = [
                    number for number in matching_rows if number != row_number
                ]

    for row in row_data:
        values = row["values"]

        def get_value(field: str) -> str:
            index = column_indexes[field]
            return values[index].strip() if index < len(values) else ""

        if len(values) > len(headers):
            add_issue(
                row, "additional_values", "Row has values beyond the header columns", "ERROR",
                "This CSV row contains more values than the header defines; some values cannot be mapped safely.",
                "Align the row values with the declared column headers.",
            )

        for field in REQUIRED_COLUMNS:
            if not get_value(field):
                if field == "simulated_apaar_id":
                    add_issue(
                        row, field, "Missing simulated APAAR ID", "ERROR",
                        "No simulated identifier was provided. Format checks do not verify an official identity.",
                        "Provide a fictional test value that matches the documented demo pattern, or review the source data.",
                    )
                elif field == "enrolment_end_date":
                    continue
                else:
                    add_issue(
                        row, field, "Missing required field", "ERROR",
                        f"The required {field.replace('_', ' ')} value is blank.",
                        f"Provide the original {field.replace('_', ' ')} value; do not guess it.",
                    )

        simulated_id = get_value("simulated_apaar_id")
        if simulated_id and not id_pattern.fullmatch(simulated_id):
            add_issue(
                row, "simulated_apaar_id", "Invalid simulated ID format", "ERROR",
                f"The value does not match the configured demo-only pattern {id_pattern.pattern!r}. "
                "This is a format check only, not official APAAR verification.",
                f"Check the fictional value against {id_pattern.pattern!r}; do not create or infer an ID.",
            )

        institution = get_value("institution")
        if institution:
            matched_institution = institution_aliases.get(institution.casefold())
            if matched_institution != institution_id:
                add_issue(
                    row, "institution", "Institution does not match selected college", "ERROR",
                    "The institution value is unknown or does not match the selected fictional college.",
                    "Use the selected college's institution ID, code, or exact registered name.",
                )

        status = get_value("enrolment_status")
        if status and status.upper() not in ALLOWED_STATUSES:
            add_issue(
                row, "enrolment_status", "Unsupported enrolment status", "ERROR",
                "The status must be ACTIVE, INACTIVE, or COMPLETED.",
                "Use one of the supported status values.",
            )

        seat_category = get_value("seat_category")
        if seat_category and seat_category.upper() not in ALLOWED_SEAT_CATEGORIES:
            add_issue(
                row, "seat_category", "Unsupported seat category", "ERROR",
                "The seat category is not supported by the existing demo database.",
                "Use REGULAR, SUPERNUMERARY, NRI, OCI, or FN.",
            )

        start_value = get_value("enrolment_start_date")
        start_date = _parse_date(start_value) if start_value else None
        if start_value and start_date is None:
            add_issue(
                row, "enrolment_start_date", "Invalid date", "ERROR",
                "The enrolment start date must be a real calendar date in YYYY-MM-DD format.",
                "Enter a real date as YYYY-MM-DD.",
            )

        end_value = get_value("enrolment_end_date")
        end_date = _parse_date(end_value) if end_value else None
        if end_value and end_date is None:
            add_issue(
                row, "enrolment_end_date", "Invalid date", "ERROR",
                "The enrolment end date must be a real calendar date in YYYY-MM-DD format.",
                "Enter a real date as YYYY-MM-DD, or leave the optional end date blank.",
            )
        elif start_date and end_date and end_date < start_date:
            add_issue(
                row, "enrolment_end_date", "End date is earlier than start date", "ERROR",
                "The enrolment end date cannot precede its start date.",
                "Check both dates against the source record.",
            )

        matching_rows = duplicate_rows.get(row["row_number"])
        if matching_rows:
            add_issue(
                row, "simulated_apaar_id", "Repeated simulated ID in upload", "WARNING",
                f"This fictional identifier also appears on CSV row(s) "
                f"{', '.join(str(number) for number in matching_rows)}. "
                "This is a review alert, not a fraud finding.",
                "Compare the source rows and review manually; no identifier or record was changed.",
            )

    findings = []
    for row in row_data:
        if row["issues"]:
            findings.extend(row["issues"])
        else:
            findings.append({
                "row_number": row["row_number"],
                "field": "",
                "issue": "No issues detected",
                "severity": "VALID",
                "explanation": "This row passed the configured demo data-quality checks only.",
                "suggested_correction": "",
            })

    total_rows = len(row_data)
    rows_with_errors = sum(
        any(issue["severity"] == "ERROR" for issue in row["issues"])
        for row in row_data
    )
    rows_with_warnings = sum(
        any(issue["severity"] == "WARNING" for issue in row["issues"])
        for row in row_data
    )
    summary = {
        "total_rows": total_rows,
        "valid_rows": sum(not row["issues"] for row in row_data),
        "rows_with_errors": rows_with_errors,
        "rows_with_warnings": rows_with_warnings,
        "repeated_ids": sum(len(numbers) > 1 for numbers in id_rows.values()),
    }
    return [
        {
            "row_number": row["row_number"],
            "raw_values": row["raw_values"],
            "has_errors": any(issue["severity"] == "ERROR" for issue in row["issues"]),
            "has_warnings": any(issue["severity"] == "WARNING" for issue in row["issues"]),
        }
        for row in row_data
    ], {"summary": summary, "results": findings}


@app.errorhandler(FileNotFoundError)
def handle_database_not_ready(error: FileNotFoundError):
    app.logger.warning("Database is not initialized: %s", error)
    return jsonify({"error": str(error)}), 503


@app.errorhandler(sqlite3.Error)
def handle_database_error(error: sqlite3.Error):
    app.logger.exception("A database request failed")
    return jsonify({"error": "The local demo database request failed."}), 500


@app.errorhandler(RequestEntityTooLarge)
def handle_upload_too_large(_error: RequestEntityTooLarge):
    return jsonify({"error": "The CSV file exceeds the 5 MB upload limit."}), 413


@app.errorhandler(UploadError)
def handle_upload_error(error: UploadError):
    return jsonify({"error": str(error), **error.details}), 400


@app.get("/")
def home():
    return redirect("/login.html")


@app.get("/<path:filename>")
def frontend_file(filename: str):
    if filename not in FRONTEND_FILES:
        abort(404)
    if filename == "government.html":
        user, error = _require_government_admin()
        if error:
            if error[1] == 401:
                return redirect("/login.html?next=government.html")
            return error
    return send_from_directory(PROJECT_DIR, filename)


def _auth_schema_unavailable():
    return jsonify({"error": AUTH_SCHEMA_UNAVAILABLE_MESSAGE}), 503


def _set_auth_cookies(response, session_token: str, csrf_token: str, expires_at: str):
    secure = request.is_secure or bool(app.config.get("SESSION_COOKIE_SECURE", False))
    expires = datetime.fromisoformat(expires_at)
    max_age = int(SESSION_LIFETIME.total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=max_age,
        expires=expires,
        httponly=True,
        secure=secure,
        samesite="Lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=max_age,
        expires=expires,
        httponly=False,
        secure=secure,
        samesite="Lax",
        path="/",
    )


def _clear_auth_cookies(response):
    secure = request.is_secure or bool(app.config.get("SESSION_COOKIE_SECURE", False))
    response.delete_cookie(
        SESSION_COOKIE, path="/", httponly=True, secure=secure, samesite="Lax"
    )
    response.delete_cookie(
        CSRF_COOKIE, path="/", httponly=False, secure=secure, samesite="Lax"
    )
    return response


@app.post("/api/auth/login")
def auth_login():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Submit valid JSON credentials."}), 400
    identifier = payload.get("identifier", payload.get("email", ""))
    password = payload.get("password", "")
    if not isinstance(identifier, str) or not identifier.strip() or not isinstance(password, str) or not password:
        return jsonify({"error": "Enter a username or email address and password."}), 400
    if not DATABASE_PATH.is_file():
        return _auth_schema_unavailable()

    try:
        with closing(connect_database(DATABASE_PATH)) as connection:
            if not auth_schema_installed(connection):
                return _auth_schema_unavailable()
            with connection:
                user = authenticate_user(connection, identifier, password)
                if user is None:
                    record_auth_event(
                        connection,
                        username=identifier,
                        event_type="LOGIN_FAILURE",
                    )
                else:
                    revoke_session(connection, request.cookies.get(SESSION_COOKIE))
                    session_token, csrf_token, expires_at = issue_session(
                        connection, user["user_id"]
                    )
                    record_auth_event(
                        connection,
                        username=user["username"],
                        user_id=user["user_id"],
                        event_type="LOGIN_SUCCESS",
                    )
    except AuthSchemaError:
        return _auth_schema_unavailable()

    if user is None:
        return jsonify({"error": "Invalid username/email or password."}), 401

    response = jsonify({
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
            "institution_id": user["institution_id"],
        }
    })
    _set_auth_cookies(response, session_token, csrf_token, expires_at)
    return response


@app.post("/api/auth/logout")
def auth_logout():
    if not DATABASE_PATH.is_file():
        return _auth_schema_unavailable()
    session_token = request.cookies.get(SESSION_COOKIE)

    try:
        with closing(connect_database(DATABASE_PATH)) as connection:
            if not auth_schema_installed(connection):
                return _auth_schema_unavailable()
            with connection:
                if not session_token:
                    response = jsonify({"error": "Not authenticated."})
                    status = 401
                else:
                    user = resolve_session(connection, session_token)
                    if user is None:
                        response = jsonify({"error": "Not authenticated."})
                        status = 401
                    elif not valid_csrf_token(
                        user,
                        request.headers.get("X-CSRF-Token"),
                        request.cookies.get(CSRF_COOKIE),
                    ):
                        return jsonify({"error": "A valid CSRF token is required."}), 403
                    else:
                        revoke_session(connection, session_token)
                        record_auth_event(
                            connection,
                            username=user["username"],
                            user_id=user["user_id"],
                            event_type="LOGOUT",
                        )
                        response = jsonify({"status": "logged_out"})
                        status = 200
    except AuthSchemaError:
        return _auth_schema_unavailable()

    return _clear_auth_cookies(response), status


def _require_government_admin():
    if not DATABASE_PATH.is_file():
        return None, (jsonify({"error": AUTH_SCHEMA_UNAVAILABLE_MESSAGE}), 503)
    try:
        with closing(connect_database(DATABASE_PATH)) as connection:
            if not auth_schema_installed(connection):
                return None, (jsonify({"error": AUTH_SCHEMA_UNAVAILABLE_MESSAGE}), 503)
            with connection:
                user = resolve_session(connection, request.cookies.get(SESSION_COOKIE))
    except AuthSchemaError:
        return None, (jsonify({"error": AUTH_SCHEMA_UNAVAILABLE_MESSAGE}), 503)
    if user is None:
        return None, (jsonify({"error": "Authentication is required."}), 401)
    if user["role"] != "GOVERNMENT_ADMIN":
        return None, (jsonify({"error": "Government Admin access is required."}), 403)
    return user, None


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


@app.get("/api/government/dashboard")
def government_dashboard():
    _user, error = _require_government_admin()
    if error:
        return error
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )

    state_filter = request.args.get("state", "").strip()
    college_filter = request.args.get("college", "").strip()
    status_filter = request.args.get("status", "").strip()
    with closing(connect_database(DATABASE_PATH)) as connection:
        has_details = _table_exists(connection, "institution_details")
        if has_details:
            institution_rows = connection.execute(
                """
                SELECT i.institution_id, i.institution_name, d.state, d.institution_status
                FROM institutions AS i
                LEFT JOIN institution_details AS d ON d.institution_id = i.institution_id
                ORDER BY i.institution_name COLLATE NOCASE
                """
            ).fetchall()
        else:
            institution_rows = connection.execute(
                """
                SELECT institution_id, institution_name, NULL AS state,
                       NULL AS institution_status
                FROM institutions
                ORDER BY institution_name COLLATE NOCASE
                """
            ).fetchall()

        student_counts = {
            row["institution_id"]: row["record_count"]
            for row in connection.execute(
                """
                SELECT institution_id, COUNT(*) AS record_count
                FROM student_enrolments GROUP BY institution_id
                """
            ).fetchall()
        }
        if _table_exists(connection, "dataset_student_records"):
            for row in connection.execute(
                """
                SELECT institution_id, COUNT(*) AS record_count
                FROM dataset_student_records GROUP BY institution_id
                """
            ).fetchall():
                student_counts[row["institution_id"]] = (
                    student_counts.get(row["institution_id"], 0) + row["record_count"]
                )

        issue_counts: dict[str, int] = {}
        if _table_exists(connection, "validation_results"):
            for row in connection.execute(
                """
                SELECT e.institution_id, COUNT(*) AS issue_count
                FROM validation_results AS v
                JOIN student_enrolments AS e ON e.record_id = v.record_id
                WHERE v.review_status IN ('PENDING', 'MANUAL_REVIEW')
                GROUP BY e.institution_id
                """
            ).fetchall():
                issue_counts[row["institution_id"]] = row["issue_count"]
        if _table_exists(connection, "csv_validation_results") and _table_exists(connection, "csv_uploads"):
            for row in connection.execute(
                """
                SELECT u.institution_id, COUNT(*) AS issue_count
                FROM csv_validation_results AS v
                JOIN csv_upload_rows AS r
                  ON r.batch_id = v.batch_id AND r.row_number = v.row_number
                JOIN csv_uploads AS u ON u.batch_id = v.batch_id
                WHERE v.severity IN ('ERROR', 'WARNING')
                GROUP BY u.institution_id
                """
            ).fetchall():
                issue_counts[row["institution_id"]] = (
                    issue_counts.get(row["institution_id"], 0) + row["issue_count"]
                )

    colleges = []
    for row in institution_rows:
        issue_count = issue_counts.get(row["institution_id"], 0)
        college = {
            "college_id": row["institution_id"],
            "college_name": row["institution_name"],
            "state": row["state"],
            "institution_status": row["institution_status"],
            "student_count": student_counts.get(row["institution_id"], 0),
            "validation_issue_count": issue_count,
            "monitoring_status": "Needs attention" if issue_count else "No open issues",
        }
        colleges.append(college)

    state_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for college in colleges:
        if college["state"]:
            state_counts[college["state"]] = state_counts.get(college["state"], 0) + 1
        status = college["monitoring_status"]
        status_counts[status] = status_counts.get(status, 0) + 1

    filtered_colleges = [
        college for college in colleges
        if (not state_filter or college["state"] == state_filter)
        and (not college_filter or college["college_id"] == college_filter)
        and (not status_filter or college["monitoring_status"] == status_filter)
    ]
    return jsonify({
        "summary": {
            "registered_colleges": len(colleges),
            "student_records": sum(college["student_count"] for college in colleges),
            "pending_validation_issues": sum(issue_counts.values()),
            "colleges_requiring_attention": sum(
                college["monitoring_status"] == "Needs attention" for college in colleges
            ),
        },
        "state_data_available": has_details and any(college["state"] for college in colleges),
        "state_distribution": [
            {"state": state, "college_count": count}
            for state, count in sorted(state_counts.items())
        ],
        "status_distribution": [
            {"status": status, "college_count": count}
            for status, count in sorted(status_counts.items())
        ],
        "colleges": filtered_colleges,
        "available_states": sorted(state_counts),
        "available_statuses": sorted(status_counts),
        "filters": {
            "state": state_filter,
            "college": college_filter,
            "status": status_filter,
        },
        "status_notice": "Monitoring status is derived from outstanding validation findings; it is not an official institution status.",
    })


@app.get("/api/health")
def health():
    rows = query_rows("SELECT COUNT(*) AS institution_count FROM institutions")
    return jsonify({"status": "ok", "institution_count": rows[0]["institution_count"]})


@app.get("/api/upload-config")
def upload_config():
    try:
        re.compile(SIMULATED_ID_PATTERN)
    except re.error as error:
        app.logger.error("Invalid configured simulated ID pattern: %s", error)
        return jsonify({"error": "The simulated ID format rule is not a valid regular expression."}), 500
    return jsonify({
        "required_columns": list(REQUIRED_COLUMNS),
        "optional_columns": list(OPTIONAL_COLUMNS),
        "optional_values": {"enrolment_end_date": "Blank is allowed for active enrolments."},
        "simulated_id_pattern": SIMULATED_ID_PATTERN,
        "supported_statuses": sorted(ALLOWED_STATUSES),
        "supported_seat_categories": sorted(ALLOWED_SEAT_CATEGORIES),
        "identity_notice": "Simulated ID format checks do not verify official APAAR IDs or identity.",
    })


@app.get("/api/institutions")
def institutions():
    return jsonify(
        query_rows(
            """
            SELECT i.institution_id, i.institution_name, i.institution_code,
                   i.is_fictional, limits.programme, limits.academic_year,
                   limits.seat_category, limits.approved_seats,
                   limits.is_fictional_configuration
            FROM institutions AS i
            LEFT JOIN intake_limits AS limits
                ON limits.institution_id = i.institution_id
            ORDER BY i.institution_id, limits.programme, limits.seat_category
            """
        )
    )


@app.post("/api/uploads")
def upload_csv():
    uploaded_file = request.files.get("file")
    institution_id = (request.form.get("institution_id") or "").strip()
    if uploaded_file is None or not uploaded_file.filename:
        raise UploadError("Choose a CSV file to upload.")
    if not uploaded_file.filename.lower().endswith(".csv"):
        raise UploadError("Choose a file with the .csv extension.")
    if not institution_id:
        raise UploadError("Select the fictional college submitting this CSV.")
    content = uploaded_file.read()
    if not content:
        raise UploadError("The selected CSV file is empty.")

    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise UploadError("The CSV is unreadable. Save it as UTF-8 CSV and try again.") from error

    try:
        reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
        headers = next(reader, None)
        if not headers or not any(header.strip() for header in headers):
            raise UploadError("The CSV is empty or has no readable header row.")
        normalized_headers = [header.strip().casefold() for header in headers]
        if len(normalized_headers) != len(set(normalized_headers)):
            raise UploadError("The CSV contains duplicate column names. Rename duplicate headers and try again.")
        missing_columns = [column for column in REQUIRED_COLUMNS if column not in normalized_headers]
        if missing_columns:
            raise UploadError(
                "The CSV is missing required column(s).",
                details={"missing_columns": missing_columns, "required_columns": list(REQUIRED_COLUMNS)},
            )
        csv_rows = list(reader)
    except csv.Error as error:
        raise UploadError(f"The CSV could not be read: {error}") from error
    if not any(row and any(value.strip() for value in row) for row in csv_rows):
        raise UploadError("The CSV has a header but contains no student rows.")

    try:
        id_pattern = re.compile(SIMULATED_ID_PATTERN)
    except re.error as error:
        app.logger.error("Invalid configured simulated ID pattern: %s", error)
        return jsonify({"error": "The simulated ID format rule is not a valid regular expression."}), 500

    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )

    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, UPLOAD_TABLES):
            return jsonify({
                "error": "The database is missing the CSV upload schema. Run `py database.py` to apply the safe additive setup."
            }), 503
        institution_rows = connection.execute(
            """
            SELECT institution_id, institution_name, institution_code
            FROM institutions
            """
        ).fetchall()
        selected_institution = next(
            (row for row in institution_rows if row["institution_id"] == institution_id),
            None,
        )
        if selected_institution is None:
            raise UploadError("Select a college listed in the existing demo database.")
        institution_aliases = {}
        for row in institution_rows:
            for alias in (row["institution_id"], row["institution_name"], row["institution_code"]):
                institution_aliases[alias.strip().casefold()] = row["institution_id"]

        digest = hashlib.sha256(institution_id.encode("utf-8") + b"\0" + content).hexdigest()
        existing = connection.execute(
            """
            SELECT report_json FROM csv_uploads
            WHERE institution_id = ? AND file_sha256 = ?
            """,
            (institution_id, digest),
        ).fetchone()
        if existing:
            report = json.loads(existing["report_json"])
            report["already_processed"] = True
            return jsonify(report), 200

        row_records, report = validate_csv_rows(
            headers, csv_rows, institution_id, institution_aliases, id_pattern
        )
        if not row_records:
            raise UploadError("The CSV has a header but contains no student rows.")

        batch_id = f"UPLOAD-{digest[:32]}"
        report.update({
            "batch_id": batch_id,
            "filename": Path(uploaded_file.filename).name[:255],
            "already_processed": False,
            "simulated_id_pattern": SIMULATED_ID_PATTERN,
        })
        summary_json = json.dumps(report["summary"], ensure_ascii=False)
        report_json = json.dumps(report, ensure_ascii=False)
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO demo_upload_batches (batch_id, institution_id, label)
                    VALUES (?, ?, ?)
                    """,
                    (batch_id, institution_id, f"CSV upload - {Path(uploaded_file.filename).name[:220]}"),
                )
                connection.execute(
                    """
                    INSERT INTO csv_uploads
                        (batch_id, institution_id, file_sha256, original_filename,
                         row_count, summary_json, report_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id, institution_id, digest,
                        Path(uploaded_file.filename).name[:255],
                        report["summary"]["total_rows"], summary_json, report_json,
                    ),
                )
                connection.executemany(
                    """
                    INSERT INTO csv_upload_rows
                        (batch_id, row_number, raw_values_json, has_errors, has_warnings)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            batch_id, row["row_number"],
                            json.dumps(row["raw_values"], ensure_ascii=False),
                            int(row["has_errors"]), int(row["has_warnings"]),
                        )
                        for row in row_records
                    ],
                )
                connection.executemany(
                    """
                    INSERT INTO csv_validation_results
                        (result_id, batch_id, row_number, field, issue, severity,
                         explanation, suggested_correction)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            f"{batch_id}-R{finding['row_number']:05d}-I{index:03d}",
                            batch_id, finding["row_number"], finding["field"],
                            finding["issue"], finding["severity"],
                            finding["explanation"], finding["suggested_correction"],
                        )
                        for index, finding in enumerate(report["results"], start=1)
                    ],
                )
        except sqlite3.IntegrityError:
            # A simultaneous identical upload may win the unique checksum constraint.
            duplicate = connection.execute(
                """
                SELECT report_json FROM csv_uploads
                WHERE institution_id = ? AND file_sha256 = ?
                """,
                (institution_id, digest),
            ).fetchone()
            if duplicate is None:
                raise
            duplicate_report = json.loads(duplicate["report_json"])
            duplicate_report["already_processed"] = True
            return jsonify(duplicate_report), 200

    return jsonify(report), 201


@app.get("/api/uploads/<batch_id>")
def uploaded_report(batch_id: str):
    rows = query_rows(
        "SELECT report_json FROM csv_uploads WHERE batch_id = ?",
        (batch_id,),
    )
    if not rows:
        return jsonify({"error": "Upload batch not found."}), 404
    return jsonify(json.loads(rows[0]["report_json"]))


def _admission_monitoring(connection: sqlite3.Connection) -> dict:
    settings = connection.execute(
        """
        SELECT setting_value FROM admission_monitoring_settings
        WHERE setting_key = 'near_limit_percent'
        """
    ).fetchone()
    near_limit_percent = settings["setting_value"] if settings else 80
    limit_rows = connection.execute(
        """
        SELECT institution_id, programme, academic_year, approved_seats
        FROM intake_limits
        WHERE seat_category = 'REGULAR'
        """
    ).fetchall()
    enrolment_rows = connection.execute(
        """
        SELECT institution_id, programme, academic_year, seat_category, record_id
        FROM student_enrolments
        WHERE active_status = 'ACTIVE'
        ORDER BY record_id
        """
    ).fetchall()
    group_keys = {
        (row["institution_id"], row["programme"], row["academic_year"])
        for row in limit_rows
    }
    group_keys.update(
        (row["institution_id"], row["programme"], row["academic_year"])
        for row in enrolment_rows
    )
    limits = {
        (row["institution_id"], row["programme"], row["academic_year"]): row["approved_seats"]
        for row in limit_rows
    }
    enrolments_by_group: dict[tuple[str, str, str], dict[str, list[str]]] = {}
    for row in enrolment_rows:
        key = (row["institution_id"], row["programme"], row["academic_year"])
        categories = enrolments_by_group.setdefault(key, {})
        categories.setdefault(row["seat_category"], []).append(row["record_id"])
    warning_record_ids = {
        row["record_id"]
        for row in connection.execute(
            """
            SELECT imported.record_id
            FROM csv_imported_enrolments AS imported
            JOIN csv_upload_rows AS uploaded
              ON uploaded.batch_id = imported.batch_id
             AND uploaded.row_number = imported.row_number
            WHERE uploaded.has_warnings = 1 AND uploaded.has_errors = 0
            """
        ).fetchall()
    }

    institutions = {
        row["institution_id"]: row["institution_name"]
        for row in connection.execute(
            "SELECT institution_id, institution_name FROM institutions"
        ).fetchall()
    }
    groups = []
    for institution_id, programme, academic_year in sorted(group_keys):
        categories = enrolments_by_group.get(
            (institution_id, programme, academic_year), {}
        )
        regular_records = categories.get("REGULAR", [])
        regular_count = len(regular_records)
        approved_seats = limits.get((institution_id, programme, academic_year))
        excess = max(regular_count - approved_seats, 0) if approved_seats is not None else 0
        intake_used_percent = (
            None if approved_seats is None
            else round(regular_count * 100 / approved_seats, 1) if approved_seats
            else (100.0 if regular_count else 0.0)
        )
        if approved_seats is None:
            status = "Limit Not Set"
            remaining = None
        else:
            remaining = max(approved_seats - regular_count, 0)
            if excess:
                status = "Possible Excess"
            elif regular_count > 0 and (
                approved_seats == 0
                or regular_count * 100 >= approved_seats * near_limit_percent
            ):
                status = "Near Limit"
            else:
                status = "Within Limit"
        groups.append({
            "institution_id": institution_id,
            "institution_name": institutions.get(institution_id, institution_id),
            "programme": programme,
            "academic_year": academic_year,
            "approved_regular_seats": approved_seats,
            "active_regular_enrolments": regular_count,
            "remaining_regular_seats": remaining,
            "possible_excess": excess,
            "intake_used_percent": intake_used_percent,
            "status": status,
            "near_limit_percent": near_limit_percent,
            "seat_categories": {
                category: {
                    "count": len(record_ids),
                    "record_ids": record_ids,
                    "warning_record_ids": [
                        record_id for record_id in record_ids
                        if record_id in warning_record_ids
                    ],
                }
                for category, record_ids in sorted(categories.items())
            },
            "regular_record_ids": regular_records,
            "is_fictional_configuration": True,
        })
    return {
        "near_limit_percent": near_limit_percent,
        "threshold_notice": "Configurable demo warning threshold only; not an official AICTE rule.",
        "groups": groups,
    }


@app.get("/api/admission-monitoring")
def admission_monitoring():
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, {"admission_monitoring_settings"}):
            return jsonify({
                "error": "Admission monitoring tables are missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        return jsonify(_admission_monitoring(connection))


@app.post("/api/admission-monitoring/config")
def configure_admission_limit():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise UploadError("Submit valid JSON intake settings.")
    institution_id = str(payload.get("institution_id", "")).strip()
    programme = str(payload.get("programme", "")).strip()
    academic_year = str(payload.get("academic_year", "")).strip()
    try:
        approved_seats = int(payload.get("approved_regular_seats"))
        near_limit_percent = int(payload.get("near_limit_percent"))
    except (TypeError, ValueError):
        raise UploadError("Approved seats and warning threshold must be whole numbers.")
    if not institution_id or not programme or not academic_year:
        raise UploadError("Institution, programme, and academic year are required.")
    if approved_seats < 0 or approved_seats > 1000000:
        raise UploadError("Approved regular intake must be from 0 to 1,000,000.")
    if near_limit_percent < 1 or near_limit_percent > 100:
        raise UploadError("The demo near-limit threshold must be from 1 to 100 percent.")
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, {"admission_monitoring_settings"}):
            return jsonify({
                "error": "Admission monitoring tables are missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        institution = connection.execute(
            "SELECT 1 FROM institutions WHERE institution_id = ?",
            (institution_id,),
        ).fetchone()
        if institution is None:
            raise UploadError("Select a college listed in the shared database.")
        with connection:
            connection.execute(
                """
                INSERT INTO intake_limits
                    (institution_id, programme, academic_year, seat_category,
                     approved_seats, is_fictional_configuration)
                VALUES (?, ?, ?, 'REGULAR', ?, 1)
                ON CONFLICT (institution_id, programme, academic_year, seat_category)
                DO UPDATE SET approved_seats = excluded.approved_seats,
                              is_fictional_configuration = 1
                """,
                (institution_id, programme, academic_year, approved_seats),
            )
            connection.execute(
                """
                INSERT INTO admission_monitoring_settings (setting_key, setting_value)
                VALUES ('near_limit_percent', ?)
                ON CONFLICT (setting_key)
                DO UPDATE SET setting_value = excluded.setting_value
                """,
                (near_limit_percent,),
            )
        return jsonify(_admission_monitoring(connection))


@app.post("/api/uploads/<batch_id>/import")
def import_uploaded_batch(batch_id: str):
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, UPLOAD_TABLES):
            return jsonify({
                "error": "The database is missing the import schema. Run `py database.py` to apply the safe additive setup."
            }), 503
        connection.execute("BEGIN IMMEDIATE")
        batch = connection.execute(
            """
            SELECT institution_id, report_json FROM csv_uploads
            WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()
        if batch is None:
            return jsonify({"error": "Upload batch not found."}), 404

        previous = connection.execute(
            """
            SELECT imported_rows, rejected_rows, warning_only_rows
            FROM csv_import_batches WHERE batch_id = ?
            """,
            (batch_id,),
        ).fetchone()
        if previous:
            return jsonify({
                "batch_id": batch_id,
                "already_imported": True,
                "imported_rows": previous["imported_rows"],
                "rejected_rows": previous["rejected_rows"],
                "warning_only_rows": previous["warning_only_rows"],
            })

        source_rows = connection.execute(
            """
            SELECT row_number, raw_values_json, has_errors, has_warnings
            FROM csv_upload_rows WHERE batch_id = ? ORDER BY row_number
            """,
            (batch_id,),
        ).fetchall()
        report = json.loads(batch["report_json"])
        rejected_rows = sum(bool(row["has_errors"]) for row in source_rows)
        warning_only_rows = sum(
            bool(row["has_warnings"]) and not bool(row["has_errors"])
            for row in source_rows
        )
        institution_rows = connection.execute(
            "SELECT institution_id, institution_name, institution_code FROM institutions"
        ).fetchall()
        institution_aliases = {}
        for institution in institution_rows:
            for alias in (
                institution["institution_id"],
                institution["institution_name"],
                institution["institution_code"],
            ):
                institution_aliases[alias.strip().casefold()] = institution["institution_id"]

        eligible = []
        for row in source_rows:
            if row["has_errors"]:
                continue
            values = {
                str(key).strip().casefold(): value
                for key, value in json.loads(row["raw_values_json"]).items()
                if not key.startswith("_")
            }

            def field_value(name: str) -> str:
                return str(values.get(name, "")).strip()

            mapped_institution = institution_aliases.get(field_value("institution").casefold())
            if mapped_institution != batch["institution_id"]:
                raise UploadError(
                    f"Saved row {row['row_number']} no longer matches the batch institution; no rows were imported."
                )
            record_id = f"ENR-{batch_id[len('UPLOAD-'):]}-R{row['row_number']:05d}"
            if connection.execute(
                "SELECT 1 FROM student_enrolments WHERE record_id = ?",
                (record_id,),
            ).fetchone():
                raise UploadError(
                    f"Record identifier collision for CSV row {row['row_number']}; no rows were imported."
                )
            eligible.append({
                "batch_id": batch_id,
                "row_number": row["row_number"],
                "record_id": record_id,
                "simulated_apaar_id": field_value("simulated_apaar_id"),
                "institution_id": mapped_institution,
                "demo_display_name": f"Demo CSV row {row['row_number']:05d}",
                "programme": field_value("programme"),
                "academic_year": field_value("academic_year"),
                "enrolment_start_date": field_value("enrolment_start_date"),
                "enrolment_end_date": field_value("enrolment_end_date") or None,
                "active_status": field_value("enrolment_status").upper(),
                "seat_category": field_value("seat_category").upper(),
            })

        try:
            with connection:
                for row in eligible:
                    connection.execute(
                        """
                        INSERT INTO student_enrolments
                            (record_id, simulated_apaar_id, institution_id, batch_id,
                             demo_display_name, programme, academic_year,
                             enrolment_start_date, enrolment_end_date, active_status,
                             seat_category)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["record_id"], row["simulated_apaar_id"],
                            row["institution_id"], row["batch_id"],
                            row["demo_display_name"], row["programme"],
                            row["academic_year"], row["enrolment_start_date"],
                            row["enrolment_end_date"], row["active_status"],
                            row["seat_category"],
                        ),
                    )
                    connection.execute(
                        """
                        INSERT INTO csv_imported_enrolments
                            (batch_id, row_number, record_id)
                        VALUES (?, ?, ?)
                        """,
                        (batch_id, row["row_number"], row["record_id"]),
                    )
                connection.execute(
                    """
                    INSERT INTO csv_import_batches
                        (batch_id, imported_rows, rejected_rows, warning_only_rows)
                    VALUES (?, ?, ?, ?)
                    """,
                    (batch_id, len(eligible), rejected_rows, warning_only_rows),
                )
                new_conflicts = _detect_duplicate_enrolments(connection)
        except sqlite3.IntegrityError as error:
            raise UploadError(
                "The import could not be completed because a database constraint rejected a row. No rows from this batch were imported."
            ) from error

        return jsonify({
            "batch_id": batch_id,
            "already_imported": False,
            "imported_rows": len(eligible),
            "rejected_rows": rejected_rows,
            "warning_only_rows": warning_only_rows,
            "imported_record_ids": [row["record_id"] for row in eligible],
            "new_cross_institution_alerts": new_conflicts,
            "admission_monitoring": _admission_monitoring(connection),
        }), 201


def _conflict_payloads(connection: sqlite3.Connection) -> list[dict]:
    alerts = connection.execute(
        """
        SELECT a.alert_id, a.record_a_id, a.record_b_id, a.alert_reason,
               a.review_decision, a.reviewer_note, a.created_at, a.updated_at,
               ea.simulated_apaar_id,
               ea.institution_id AS institution_a_id,
               ia.institution_name AS institution_a,
               ea.programme AS programme_a, ea.academic_year AS academic_year_a,
               ea.enrolment_start_date AS start_a, ea.enrolment_end_date AS end_a,
               eb.institution_id AS institution_b_id,
               ib.institution_name AS institution_b,
               eb.programme AS programme_b, eb.academic_year AS academic_year_b,
               eb.enrolment_start_date AS start_b, eb.enrolment_end_date AS end_b
        FROM conflict_alerts AS a
        JOIN student_enrolments AS ea ON ea.record_id = a.record_a_id
        JOIN student_enrolments AS eb ON eb.record_id = a.record_b_id
        JOIN institutions AS ia ON ia.institution_id = ea.institution_id
        JOIN institutions AS ib ON ib.institution_id = eb.institution_id
        WHERE ea.institution_id <> eb.institution_id
        ORDER BY
            CASE a.review_decision
                WHEN 'Pending' THEN 0
                WHEN 'Clarification Requested' THEN 1
                ELSE 2
            END,
            a.created_at DESC, a.alert_id
        """
    ).fetchall()
    result = []
    for alert in alerts:
        history = connection.execute(
            """
            SELECT action, reviewer_note, created_at
            FROM review_history WHERE case_id = ?
            ORDER BY created_at DESC, review_id DESC
            """,
            (alert["alert_id"],),
        ).fetchall()
        result.append({
            "alert_id": alert["alert_id"],
            "record_a_id": alert["record_a_id"],
            "record_b_id": alert["record_b_id"],
            "masked_simulated_id": _masked_identifier(alert["simulated_apaar_id"] or ""),
            "institution_a_id": alert["institution_a_id"],
            "institution_a": alert["institution_a"],
            "programme_a": alert["programme_a"],
            "academic_year_a": alert["academic_year_a"],
            "start_a": alert["start_a"],
            "end_a": alert["end_a"],
            "institution_b_id": alert["institution_b_id"],
            "institution_b": alert["institution_b"],
            "programme_b": alert["programme_b"],
            "academic_year_b": alert["academic_year_b"],
            "start_b": alert["start_b"],
            "end_b": alert["end_b"],
            "reason": alert["alert_reason"],
            "decision": alert["review_decision"],
            "reviewer_note": alert["reviewer_note"] or "",
            "created_at": alert["created_at"],
            "updated_at": alert["updated_at"],
            "history": [dict(entry) for entry in history],
        })
    return result


@app.post("/api/conflicts/detect")
def detect_conflicts():
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, {
            "conflict_alerts", "student_enrolments", "review_history"
        }):
            return jsonify({
                "error": "Conflict review schema is missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            new_alerts = _detect_duplicate_enrolments(connection)
        return jsonify({
            "new_alerts": new_alerts,
            "alerts": _conflict_payloads(connection),
        })


@app.get("/api/conflicts")
def list_conflicts():
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, {"conflict_alerts", "review_history"}):
            return jsonify({
                "error": "Conflict review schema is missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        return jsonify({"alerts": _conflict_payloads(connection)})


@app.post("/api/conflicts/<alert_id>/review")
def review_conflict(alert_id: str):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise UploadError("Submit a valid conflict review decision.")
    decision = str(payload.get("decision", "")).strip()
    note = str(payload.get("note", "")).strip()
    if decision not in CONFLICT_REVIEW_DECISIONS:
        raise UploadError("Choose Pending, Clarification Requested, Legitimate, or Confirmed Error.")
    if len(note) > 1000:
        raise UploadError("Reviewer notes must be 1,000 characters or fewer.")
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    legacy_status = {
        "Pending": "PENDING",
        "Clarification Requested": "UNDER_REVIEW",
        "Legitimate": "DISMISSED",
        "Confirmed Error": "RESOLVED",
    }[decision]
    with closing(connect_database(DATABASE_PATH)) as connection:
        if not _tables_available(connection, {"conflict_alerts", "review_history"}):
            return jsonify({
                "error": "Conflict review schema is missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        with connection:
            changed = connection.execute(
                """
                UPDATE conflict_alerts
                SET review_decision = ?, reviewer_note = ?, status = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                  AND EXISTS (
                    SELECT 1
                    FROM student_enrolments AS ea, student_enrolments AS eb
                    WHERE ea.record_id = conflict_alerts.record_a_id
                      AND eb.record_id = conflict_alerts.record_b_id
                      AND ea.institution_id <> eb.institution_id
                  )
                """,
                (decision, note or None, legacy_status, alert_id),
            )
            if changed.rowcount == 0:
                return jsonify({"error": "Conflict alert not found."}), 404
            history_id = "REVIEW-" + hashlib.sha256(
                f"{alert_id}\0{decision}\0{note}\0{os.urandom(16).hex()}".encode("utf-8")
            ).hexdigest()[:24].upper()
            connection.execute(
                """
                INSERT INTO review_history
                    (review_id, case_id, action, reviewer_note)
                VALUES (?, ?, ?, ?)
                """,
                (history_id, alert_id, decision, note or None),
            )
        return jsonify({
            "alert": next(
                item for item in _conflict_payloads(connection)
                if item["alert_id"] == alert_id
            )
        })


@app.get("/api/dashboard-summary")
def dashboard_summary():
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(
            f"Database not found at {DATABASE_PATH}. Run `py database.py` first."
        )
    with closing(connect_database(DATABASE_PATH)) as connection:
        required = {
            "csv_imported_enrolments", "csv_upload_rows",
            "admission_monitoring_settings", "conflict_alerts",
        }
        if not _tables_available(connection, required):
            return jsonify({
                "error": "Dashboard summary tables are missing. Run `py database.py` to apply the safe additive setup."
            }), 503
        monitoring = _admission_monitoring(connection)
        review_counts = {
            row["review_decision"]: row["count"]
            for row in connection.execute(
                """
                SELECT review_decision, COUNT(*) AS count
                FROM conflict_alerts
                WHERE EXISTS (
                    SELECT 1 FROM student_enrolments AS ea
                    JOIN student_enrolments AS eb
                      ON ea.record_id = conflict_alerts.record_a_id
                     AND eb.record_id = conflict_alerts.record_b_id
                    WHERE ea.institution_id <> eb.institution_id
                )
                GROUP BY review_decision
                """
            ).fetchall()
        }
        summary = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM student_enrolments) AS total_enrolments,
                (SELECT COUNT(*) FROM csv_imported_enrolments) AS imported_enrolments,
                (SELECT COUNT(DISTINCT institution_id) FROM student_enrolments)
                    AS represented_institutions,
                (SELECT COUNT(*) FROM csv_upload_rows WHERE has_errors = 1)
                    AS uploaded_rows_with_errors,
                (SELECT COUNT(*) FROM csv_upload_rows
                    WHERE has_warnings = 1 AND has_errors = 0)
                    AS uploaded_warning_only_rows
            """
        ).fetchone()
        return jsonify({
            **dict(summary),
            "intake_near_limit_groups": sum(
                group["status"] == "Near Limit" for group in monitoring["groups"]
            ),
            "intake_possible_excess_groups": sum(
                group["status"] == "Possible Excess" for group in monitoring["groups"]
            ),
            "intake_limit_not_set_groups": sum(
                group["status"] == "Limit Not Set" for group in monitoring["groups"]
            ),
            "unresolved_cross_institution_conflicts": (
                review_counts.get("Pending", 0)
                + review_counts.get("Clarification Requested", 0)
            ),
            "conflicts_by_review_status": review_counts,
        })


@app.get("/api/enrolments")
def enrolments():
    return jsonify(
        query_rows(
            """
            SELECT e.record_id, e.simulated_apaar_id, e.demo_display_name,
                   e.institution_id, i.institution_name, e.programme,
                   e.academic_year, e.enrolment_start_date, e.enrolment_end_date,
                   e.active_status, e.seat_category, e.batch_id
            FROM student_enrolments AS e
            JOIN institutions AS i ON i.institution_id = e.institution_id
            ORDER BY e.record_id
            """
        )
    )


@app.get("/api/validation-results")
def validation_results():
    return jsonify(
        query_rows(
            """
            SELECT v.result_id, v.record_id, v.issue_type, v.severity,
                   v.description, v.review_status, v.created_at
            FROM validation_results AS v
            ORDER BY v.result_id
            """
        )
    )


@app.get("/api/conflict-alerts")
def conflict_alerts():
    return jsonify(
        query_rows(
            """
            SELECT a.alert_id, a.record_a_id, a.record_b_id, a.alert_reason,
                   a.status, a.created_at, a.updated_at
            FROM conflict_alerts AS a
            ORDER BY a.alert_id
            """
        )
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
