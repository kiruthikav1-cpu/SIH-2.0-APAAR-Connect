"""Focused standard-library tests for the SQLite setup and fictional seed data."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from database import connect_database, initialize_database


class DatabaseSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_directory.name) / "demo.sqlite3"

    def tearDown(self):
        self.temp_directory.cleanup()

    def test_initialization_creates_related_fictional_records(self):
        initialize_database(self.database_path)

        with closing(connect_database(self.database_path)) as connection:
            institution_count = connection.execute(
                "SELECT COUNT(*) FROM institutions"
            ).fetchone()[0]
            enrolment_count = connection.execute(
                "SELECT COUNT(*) FROM student_enrolments"
            ).fetchone()[0]
            linked_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM student_enrolments AS e
                JOIN institutions AS i ON i.institution_id = e.institution_id
                """
            ).fetchone()[0]
            missing_id = connection.execute(
                """
                SELECT COUNT(*) FROM student_enrolments
                WHERE record_id = 'ENR-DEMO-002' AND simulated_apaar_id IS NULL
                """
            ).fetchone()[0]
            invalid_id = connection.execute(
                """
                SELECT COUNT(*) FROM student_enrolments
                WHERE record_id = 'ENR-DEMO-003'
                  AND simulated_apaar_id = 'INVALID-DEMO-ID'
                """
            ).fetchone()[0]
            same_institution_repeat = connection.execute(
                """
                SELECT COUNT(*) FROM student_enrolments
                WHERE simulated_apaar_id = 'SIM-AP-000004'
                  AND institution_id = 'INST-DEMO-001'
                """
            ).fetchone()[0]
            cross_institution_overlap = connection.execute(
                """
                SELECT COUNT(*)
                FROM student_enrolments AS a
                JOIN student_enrolments AS b
                  ON a.simulated_apaar_id = b.simulated_apaar_id
                 AND a.institution_id <> b.institution_id
                WHERE a.simulated_apaar_id = 'SIM-AP-000004'
                  AND a.active_status = 'ACTIVE'
                  AND b.active_status = 'ACTIVE'
                  AND a.enrolment_start_date <= COALESCE(b.enrolment_end_date, '9999-12-31')
                  AND b.enrolment_start_date <= COALESCE(a.enrolment_end_date, '9999-12-31')
                """
            ).fetchone()[0]
            category_count = connection.execute(
                "SELECT COUNT(DISTINCT seat_category) FROM student_enrolments"
            ).fetchone()[0]
            fictional_limits = connection.execute(
                "SELECT COUNT(*) FROM intake_limits WHERE is_fictional_configuration = 1"
            ).fetchone()[0]
            regular_enrolment_count = connection.execute(
                """
                SELECT COUNT(*) FROM student_enrolments
                WHERE institution_id = 'INST-DEMO-001'
                  AND programme = 'B.Tech Computer Science'
                  AND academic_year = '2026-27'
                  AND seat_category = 'REGULAR'
                  AND active_status = 'ACTIVE'
                """
            ).fetchone()[0]
            regular_approved_intake = connection.execute(
                """
                SELECT approved_seats FROM intake_limits
                WHERE institution_id = 'INST-DEMO-001'
                  AND programme = 'B.Tech Computer Science'
                  AND academic_year = '2026-27'
                  AND seat_category = 'REGULAR'
                """
            ).fetchone()[0]

        self.assertEqual(institution_count, 3)
        self.assertEqual(enrolment_count, 10)
        self.assertEqual(linked_count, enrolment_count)
        self.assertEqual(missing_id, 1)
        self.assertEqual(invalid_id, 1)
        self.assertEqual(same_institution_repeat, 2)
        self.assertGreater(cross_institution_overlap, 0)
        self.assertEqual(category_count, 5)
        self.assertEqual(fictional_limits, 15)
        self.assertGreater(regular_enrolment_count, regular_approved_intake)

    def test_repeated_setup_is_idempotent_and_does_not_overwrite(self):
        initialize_database(self.database_path)
        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                """
                INSERT INTO institutions
                    (institution_id, institution_name, institution_code, is_fictional)
                VALUES ('INST-LOCAL-KEEP', 'Local test institution', 'LOCAL-KEEP', 1)
                """
            )
            connection.commit()

        initialize_database(self.database_path)

        with closing(connect_database(self.database_path)) as connection:
            counts = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "institutions",
                    "demo_upload_batches",
                    "intake_limits",
                    "student_enrolments",
                    "validation_results",
                    "conflict_alerts",
                )
            }
            preserved = connection.execute(
                """
                SELECT institution_name FROM institutions
                WHERE institution_id = 'INST-LOCAL-KEEP'
                """
            ).fetchone()[0]

        self.assertEqual(counts, {
            "institutions": 4,
            "demo_upload_batches": 3,
            "intake_limits": 15,
            "student_enrolments": 10,
            "validation_results": 6,
            "conflict_alerts": 3,
        })
        self.assertEqual(preserved, "Local test institution")

    def test_foreign_keys_reject_orphan_enrolments(self):
        initialize_database(self.database_path)

        with closing(connect_database(self.database_path)) as connection:
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO student_enrolments
                        (record_id, institution_id, batch_id, demo_display_name,
                         programme, academic_year, enrolment_start_date,
                         active_status, seat_category)
                    VALUES ('ENR-ORPHAN', 'INST-NOT-FOUND', 'BATCH-DEMO-001',
                            'Demo Learner X', 'B.Tech', '2026-27', '2026-07-01',
                            'ACTIVE', 'REGULAR')
                    """
                )

    def test_legacy_conflict_schema_migrates_without_dropping_review_status(self):
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TABLE conflict_alerts (
                alert_id TEXT PRIMARY KEY,
                record_a_id TEXT NOT NULL,
                record_b_id TEXT NOT NULL,
                alert_reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'UNDER_REVIEW', 'RESOLVED', 'DISMISSED')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (record_a_id <> record_b_id),
                UNIQUE (record_a_id, record_b_id, alert_reason)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO conflict_alerts
                (alert_id, record_a_id, record_b_id, alert_reason, status)
                VALUES ('ALERT-LEGACY', 'LEGACY-A', 'LEGACY-B', 'Fictional legacy case', 'UNDER_REVIEW')
                """
            )
            connection.commit()

        initialize_database(self.database_path)

        with closing(connect_database(self.database_path)) as connection:
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(conflict_alerts)")
            }
            migrated = connection.execute(
                """
                SELECT status, review_decision FROM conflict_alerts
                WHERE alert_id = 'ALERT-LEGACY'
                """
            ).fetchone()
        self.assertIn("review_decision", columns)
        self.assertIn("reviewer_note", columns)
        self.assertEqual(migrated["status"], "UNDER_REVIEW")
        self.assertEqual(migrated["review_decision"], "Clarification Requested")


if __name__ == "__main__":
    unittest.main()
