"""SQLite schema and repeatable fictional demo-data setup for APAAR-Connect."""

from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_PATH = PROJECT_DIR / "instance" / "apaar_connect_demo.sqlite3"

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS institutions (
        institution_id TEXT PRIMARY KEY,
        institution_name TEXT NOT NULL,
        institution_code TEXT NOT NULL UNIQUE,
        is_fictional INTEGER NOT NULL DEFAULT 1 CHECK (is_fictional IN (0, 1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS demo_upload_batches (
        batch_id TEXT PRIMARY KEY,
        institution_id TEXT NOT NULL,
        label TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS intake_limits (
        institution_id TEXT NOT NULL,
        programme TEXT NOT NULL,
        academic_year TEXT NOT NULL,
        seat_category TEXT NOT NULL CHECK (
            seat_category IN ('REGULAR', 'SUPERNUMERARY', 'NRI', 'OCI', 'FN')
        ),
        approved_seats INTEGER NOT NULL CHECK (approved_seats >= 0),
        is_fictional_configuration INTEGER NOT NULL DEFAULT 1 CHECK (
            is_fictional_configuration IN (0, 1)
        ),
        PRIMARY KEY (institution_id, programme, academic_year, seat_category),
        FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS student_enrolments (
        record_id TEXT PRIMARY KEY,
        simulated_apaar_id TEXT,
        institution_id TEXT NOT NULL,
        batch_id TEXT NOT NULL,
        demo_display_name TEXT NOT NULL,
        programme TEXT NOT NULL,
        academic_year TEXT NOT NULL,
        enrolment_start_date TEXT NOT NULL,
        enrolment_end_date TEXT,
        active_status TEXT NOT NULL CHECK (
            active_status IN ('ACTIVE', 'INACTIVE', 'COMPLETED')
        ),
        seat_category TEXT NOT NULL CHECK (
            seat_category IN ('REGULAR', 'SUPERNUMERARY', 'NRI', 'OCI', 'FN')
        ),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (
            enrolment_end_date IS NULL
            OR enrolment_end_date >= enrolment_start_date
        ),
        FOREIGN KEY (institution_id) REFERENCES institutions (institution_id),
        FOREIGN KEY (batch_id) REFERENCES demo_upload_batches (batch_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_enrolments_institution_year
        ON student_enrolments (institution_id, academic_year)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_enrolments_simulated_id
        ON student_enrolments (simulated_apaar_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS validation_results (
        result_id TEXT PRIMARY KEY,
        record_id TEXT NOT NULL,
        issue_type TEXT NOT NULL,
        severity TEXT NOT NULL CHECK (
            severity IN ('INFO', 'WARNING', 'ERROR', 'MANUAL_REVIEW')
        ),
        description TEXT NOT NULL,
        review_status TEXT NOT NULL DEFAULT 'PENDING' CHECK (
            review_status IN ('PENDING', 'APPROVED', 'REJECTED', 'MANUAL_REVIEW')
        ),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (record_id) REFERENCES student_enrolments (record_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS conflict_alerts (
        alert_id TEXT PRIMARY KEY,
        record_a_id TEXT NOT NULL,
        record_b_id TEXT NOT NULL,
        alert_reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING' CHECK (
            status IN ('PENDING', 'UNDER_REVIEW', 'RESOLVED', 'DISMISSED')
        ),
        review_decision TEXT NOT NULL DEFAULT 'Pending',
        reviewer_note TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (record_a_id <> record_b_id),
        UNIQUE (record_a_id, record_b_id, alert_reason),
        FOREIGN KEY (record_a_id) REFERENCES student_enrolments (record_id),
        FOREIGN KEY (record_b_id) REFERENCES student_enrolments (record_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS review_history (
        review_id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL,
        action TEXT NOT NULL,
        reviewer_note TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (case_id) REFERENCES conflict_alerts (alert_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csv_uploads (
        batch_id TEXT PRIMARY KEY,
        institution_id TEXT NOT NULL,
        file_sha256 TEXT NOT NULL,
        original_filename TEXT NOT NULL,
        row_count INTEGER NOT NULL CHECK (row_count >= 0),
        summary_json TEXT NOT NULL,
        report_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (institution_id, file_sha256),
        FOREIGN KEY (batch_id) REFERENCES demo_upload_batches (batch_id),
        FOREIGN KEY (institution_id) REFERENCES institutions (institution_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csv_upload_rows (
        batch_id TEXT NOT NULL,
        row_number INTEGER NOT NULL CHECK (row_number >= 2),
        raw_values_json TEXT NOT NULL,
        has_errors INTEGER NOT NULL CHECK (has_errors IN (0, 1)),
        has_warnings INTEGER NOT NULL CHECK (has_warnings IN (0, 1)),
        PRIMARY KEY (batch_id, row_number),
        FOREIGN KEY (batch_id) REFERENCES csv_uploads (batch_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csv_validation_results (
        result_id TEXT PRIMARY KEY,
        batch_id TEXT NOT NULL,
        row_number INTEGER NOT NULL,
        field TEXT NOT NULL,
        issue TEXT NOT NULL,
        severity TEXT NOT NULL CHECK (severity IN ('ERROR', 'WARNING', 'VALID')),
        explanation TEXT NOT NULL,
        suggested_correction TEXT NOT NULL DEFAULT '',
        FOREIGN KEY (batch_id, row_number)
            REFERENCES csv_upload_rows (batch_id, row_number) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csv_imported_enrolments (
        batch_id TEXT NOT NULL,
        row_number INTEGER NOT NULL,
        record_id TEXT NOT NULL UNIQUE,
        imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (batch_id, row_number),
        FOREIGN KEY (batch_id, row_number)
            REFERENCES csv_upload_rows (batch_id, row_number),
        FOREIGN KEY (record_id) REFERENCES student_enrolments (record_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csv_import_batches (
        batch_id TEXT PRIMARY KEY,
        imported_rows INTEGER NOT NULL CHECK (imported_rows >= 0),
        rejected_rows INTEGER NOT NULL CHECK (rejected_rows >= 0),
        warning_only_rows INTEGER NOT NULL CHECK (warning_only_rows >= 0),
        imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (batch_id) REFERENCES csv_uploads (batch_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS admission_monitoring_settings (
        setting_key TEXT PRIMARY KEY,
        setting_value INTEGER NOT NULL
    )
    """,
)

INSTITUTIONS = (
    ("INST-DEMO-001", "Northstar Institute of Technology (Fictional)", "DEMO-NIT-001"),
    ("INST-DEMO-002", "Riverbend College of Engineering (Fictional)", "DEMO-RCE-002"),
    ("INST-DEMO-003", "Pinecrest Technical University (Fictional)", "DEMO-PTU-003"),
)

BATCHES = (
    ("BATCH-DEMO-001", "INST-DEMO-001", "Fictional sample upload - Northstar"),
    ("BATCH-DEMO-002", "INST-DEMO-002", "Fictional sample upload - Riverbend"),
    ("BATCH-DEMO-003", "INST-DEMO-003", "Fictional sample upload - Pinecrest"),
)

_CATEGORIES = ("REGULAR", "SUPERNUMERARY", "NRI", "OCI", "FN")
_INTAKE_LIMITS = tuple(
    (institution_id, "B.Tech Computer Science", "2026-27", category, seats, 1)
    for institution_id, regular_seats in (
        ("INST-DEMO-001", 4),
        ("INST-DEMO-002", 8),
        ("INST-DEMO-003", 6),
    )
    for category, seats in zip(
        _CATEGORIES,
        (regular_seats, 2, 1, 1, 1),
    )
)

ENROLMENTS = (
    ("ENR-DEMO-001", "SIM-AP-000001", "INST-DEMO-001", "BATCH-DEMO-001",
     "Demo Learner 001", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-002", None, "INST-DEMO-001", "BATCH-DEMO-001",
     "Demo Learner 002", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-003", "INVALID-DEMO-ID", "INST-DEMO-001", "BATCH-DEMO-001",
     "Demo Learner 003", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-004", "SIM-AP-000004", "INST-DEMO-001", "BATCH-DEMO-001",
     "Demo Learner 004", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-005", "SIM-AP-000004", "INST-DEMO-001", "BATCH-DEMO-001",
     "Demo Learner 005", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-006", "SIM-AP-000004", "INST-DEMO-002", "BATCH-DEMO-002",
     "Demo Learner 006", "B.Tech Computer Science", "2026-27", "2026-08-01", None,
     "ACTIVE", "REGULAR"),
    ("ENR-DEMO-007", "SIM-AP-000007", "INST-DEMO-002", "BATCH-DEMO-002",
     "Demo Learner 007", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "NRI"),
    ("ENR-DEMO-008", "SIM-AP-000008", "INST-DEMO-002", "BATCH-DEMO-002",
     "Demo Learner 008", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "OCI"),
    ("ENR-DEMO-009", "SIM-AP-000009", "INST-DEMO-003", "BATCH-DEMO-003",
     "Demo Learner 009", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "SUPERNUMERARY"),
    ("ENR-DEMO-010", "SIM-AP-000010", "INST-DEMO-003", "BATCH-DEMO-003",
     "Demo Learner 010", "B.Tech Computer Science", "2026-27", "2026-07-01", None,
     "ACTIVE", "FN"),
)

VALIDATION_RESULTS = (
    ("VAL-DEMO-001", "ENR-DEMO-002", "MISSING_SIMULATED_APAAR_ID", "ERROR",
     "No simulated APAAR ID was supplied in this fictional example.", "PENDING"),
    ("VAL-DEMO-002", "ENR-DEMO-003", "INVALID_SIMULATED_ID_FORMAT", "ERROR",
     "The value does not match the demo-only SIM-AP-###### pattern.", "PENDING"),
    ("VAL-DEMO-003", "ENR-DEMO-004", "REPEATED_ID_WITHIN_INSTITUTION", "MANUAL_REVIEW",
     "This simulated ID is repeated in the same fictional sample upload; review both records.", "MANUAL_REVIEW"),
    ("VAL-DEMO-004", "ENR-DEMO-005", "REPEATED_ID_WITHIN_INSTITUTION", "MANUAL_REVIEW",
     "This simulated ID is repeated in the same fictional sample upload; review both records.", "MANUAL_REVIEW"),
    ("VAL-DEMO-005", "ENR-DEMO-004", "CROSS_INSTITUTION_OVERLAP", "MANUAL_REVIEW",
     "The same simulated ID has overlapping active enrolment dates at another fictional institution; this is an alert, not a fraud finding.", "MANUAL_REVIEW"),
    ("VAL-DEMO-006", "ENR-DEMO-006", "CROSS_INSTITUTION_OVERLAP", "MANUAL_REVIEW",
     "The same simulated ID has overlapping active enrolment dates at another fictional institution; this is an alert, not a fraud finding.", "MANUAL_REVIEW"),
)

CONFLICT_ALERTS = (
    ("ALERT-DEMO-001", "ENR-DEMO-004", "ENR-DEMO-005",
     "Repeated simulated ID in one institution's fictional sample upload."),
    ("ALERT-DEMO-002", "ENR-DEMO-004", "ENR-DEMO-006",
     "Same simulated ID appears at two fictional institutions with overlapping active enrolment dates."),
    ("ALERT-DEMO-003", "ENR-DEMO-005", "ENR-DEMO-006",
     "Same simulated ID appears at two fictional institutions with overlapping active enrolment dates."),
)


def connect_database(database_path: str | Path = DEFAULT_DATABASE_PATH) -> sqlite3.Connection:
    """Open a database connection with row access and foreign-key checks enabled."""
    connection = sqlite3.connect(str(database_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(database_path: str | Path = DEFAULT_DATABASE_PATH) -> Path:
    """Create missing schema and insert stable demo rows without replacing existing data."""
    resolved_path = Path(database_path).expanduser().resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)

    with closing(connect_database(resolved_path)) as connection:
        with connection:
            for statement in SCHEMA:
                connection.execute(statement)
            alert_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(conflict_alerts)").fetchall()
            }
            if "review_decision" not in alert_columns:
                connection.execute(
                    "ALTER TABLE conflict_alerts ADD COLUMN review_decision TEXT NOT NULL DEFAULT 'Pending'"
                )
            if "reviewer_note" not in alert_columns:
                connection.execute(
                    "ALTER TABLE conflict_alerts ADD COLUMN reviewer_note TEXT"
                )
            connection.execute(
                """
                UPDATE conflict_alerts
                SET review_decision = CASE status
                    WHEN 'UNDER_REVIEW' THEN 'Clarification Requested'
                    WHEN 'RESOLVED' THEN 'Confirmed Error'
                    WHEN 'DISMISSED' THEN 'Legitimate'
                    ELSE 'Pending'
                END
                WHERE review_decision = 'Pending' AND status <> 'PENDING'
                """
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO admission_monitoring_settings
                    (setting_key, setting_value)
                VALUES ('near_limit_percent', 80)
                """
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO institutions
                    (institution_id, institution_name, institution_code, is_fictional)
                VALUES (?, ?, ?, 1)
                """,
                INSTITUTIONS,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO demo_upload_batches (batch_id, institution_id, label)
                VALUES (?, ?, ?)
                """,
                BATCHES,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO intake_limits
                    (institution_id, programme, academic_year, seat_category,
                     approved_seats, is_fictional_configuration)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                _INTAKE_LIMITS,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO student_enrolments
                    (record_id, simulated_apaar_id, institution_id, batch_id,
                     demo_display_name, programme, academic_year, enrolment_start_date,
                     enrolment_end_date, active_status, seat_category)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ENROLMENTS,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO validation_results
                    (result_id, record_id, issue_type, severity, description, review_status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                VALIDATION_RESULTS,
            )
            connection.executemany(
                """
                INSERT OR IGNORE INTO conflict_alerts
                    (alert_id, record_a_id, record_b_id, alert_reason)
                VALUES (?, ?, ?, ?)
                """,
                CONFLICT_ALERTS,
            )

    return resolved_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create the APAAR-Connect demo SQLite schema and seed fictional data."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE_PATH,
        help=f"SQLite file path (default: {DEFAULT_DATABASE_PATH})",
    )
    args = parser.parse_args()

    try:
        path = initialize_database(args.database)
        with closing(connect_database(path)) as connection:
            table_counts = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "institutions",
                    "student_enrolments",
                    "validation_results",
                    "conflict_alerts",
                )
            }
        print(f"Database ready: {path}")
        print("Existing data was preserved; demo seed rows are inserted only once.")
        for table, count in table_counts.items():
            print(f"{table}: {count}")
    except (OSError, sqlite3.Error) as error:
        parser.exit(1, f"Database setup failed: {error}\n")


if __name__ == "__main__":
    main()
