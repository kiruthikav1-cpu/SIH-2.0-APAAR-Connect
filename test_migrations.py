"""Temporary-database tests for the opt-in additive schema migration."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from database import DEFAULT_DATABASE_PATH, initialize_database
from migrate import MigrationError, apply_migrations


LEGACY_TABLES = (
    "admission_monitoring_settings",
    "conflict_alerts",
    "csv_import_batches",
    "csv_imported_enrolments",
    "csv_upload_rows",
    "csv_uploads",
    "csv_validation_results",
    "demo_upload_batches",
    "institutions",
    "intake_limits",
    "review_history",
    "student_enrolments",
    "validation_results",
)


def legacy_snapshot(connection):
    placeholders = ", ".join("?" for _ in LEGACY_TABLES)
    schema = connection.execute(
    f"""
        SELECT type, name, tbl_name, sql
        FROM sqlite_master
        WHERE type IN ('table', 'index', 'trigger')
          AND name NOT LIKE 'sqlite_%'
          AND tbl_name NOT LIKE 'sqlite_%'
      AND tbl_name IN ({placeholders})
        ORDER BY type, name
    """,
    LEGACY_TABLES,
    ).fetchall()
    rows = {}
    for table in LEGACY_TABLES:
        rows[table] = connection.execute(
            f'SELECT * FROM "{table}" ORDER BY rowid'
        ).fetchall()
    return schema, rows


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_directory.name)
        self.database_path = self.directory / "apaar_connect_demo.sqlite3"
        initialize_database(self.database_path)

    def tearDown(self):
        self.temp_directory.cleanup()

    def apply(self, target=None, expected=None):
        return apply_migrations(
            target or self.database_path,
            expected_database_path=expected or self.database_path,
        )

    def test_migration_preserves_legacy_schema_and_records_and_backs_up_first(self):
        with closing(sqlite3.connect(self.database_path)) as connection:
            before = legacy_snapshot(connection)

        result = self.apply()

        self.assertEqual(result.applied_versions, ("001",))
        self.assertTrue(result.backup_path.is_file())
        with closing(sqlite3.connect(result.backup_path)) as backup:
            self.assertEqual(legacy_snapshot(backup), before)
            self.assertNotIn(
                "schema_migrations",
                {row[0] for row in backup.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )},
            )

        with closing(sqlite3.connect(self.database_path)) as connection:
            after = legacy_snapshot(connection)
            self.assertEqual(after, before)
            self.assertEqual(
                connection.execute("PRAGMA foreign_key_check").fetchall(), []
            )
            applied = connection.execute(
                "SELECT version, name FROM schema_migrations"
            ).fetchall()
            self.assertEqual(applied, [("001", "add_dataset_and_access_schema")])
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM institutions").fetchone()[0],
                3,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM student_enrolments").fetchone()[0],
                10,
            )

    def test_migration_rerun_is_a_no_op(self):
        first = self.apply()
        with closing(sqlite3.connect(self.database_path)) as connection:
            before = legacy_snapshot(connection)
            all_tables_before = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            all_indexes_before = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' ORDER BY name"
            ).fetchall()

        second = self.apply()

        self.assertEqual(first.applied_versions, ("001",))
        self.assertEqual(second.applied_versions, ())
        self.assertIsNone(second.backup_path)
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(legacy_snapshot(connection), before)
            self.assertEqual(
                connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
                ).fetchall(),
                all_tables_before,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index' ORDER BY name"
                ).fetchall(),
                all_indexes_before,
            )

    def test_path_guard_refuses_unexpected_database_without_modification(self):
        other_path = self.directory / "other.sqlite3"
        initialize_database(other_path)
        with closing(sqlite3.connect(other_path)) as connection:
            before = legacy_snapshot(connection)

        with self.assertRaisesRegex(MigrationError, "unexpected migration target"):
            self.apply(target=other_path, expected=self.database_path)

        with closing(sqlite3.connect(other_path)) as connection:
            self.assertEqual(legacy_snapshot(connection), before)
            self.assertNotIn(
                "schema_migrations",
                {row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )},
            )
        self.assertEqual(list(self.directory.glob("other.sqlite3.backup-*")), [])

    def test_unrecognized_database_is_refused_without_creating_schema_or_backup(self):
        empty_path = self.directory / "empty.sqlite3"
        sqlite3.connect(empty_path).close()

        with self.assertRaisesRegex(MigrationError, "required project tables are missing"):
            self.apply(target=empty_path, expected=empty_path)

        with closing(sqlite3.connect(empty_path)) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall(),
                [],
            )
        self.assertEqual(list(self.directory.glob("empty.sqlite3.backup-*")), [])

    def test_migration_failure_rolls_back_schema_and_preserves_legacy_records(self):
        migration_directory = self.directory / "broken_migrations"
        migration_directory.mkdir()
        (migration_directory / "001_broken.sql").write_text(
            "CREATE TABLE migration_probe (value TEXT);\n"
            "INVALID SQL STATEMENT;\n",
            encoding="utf-8",
        )
        with closing(sqlite3.connect(self.database_path)) as connection:
            before = legacy_snapshot(connection)

        with self.assertRaises(sqlite3.OperationalError):
            apply_migrations(
                self.database_path,
                expected_database_path=self.database_path,
                migrations_directory=migration_directory,
            )

        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(legacy_snapshot(connection), before)
            table_names = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertNotIn("migration_probe", table_names)
            self.assertNotIn("schema_migrations", table_names)

    def test_new_schema_preserves_source_fields_and_enforces_key_relationships(self):
        self.apply()
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            detail_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(institution_details)")
            }
            student_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(dataset_student_records)")
            }
            self.assertTrue({"state", "data_classification"}.issubset(detail_columns))
            self.assertTrue({
                "student_name", "admission_number", "roll_number", "registration_number",
                "degree", "department", "semester", "course_name", "institution_id",
                "college_name", "state", "phone_number", "gender", "date_of_birth",
                "enrolment_status", "enrolment_start_date", "enrolment_end_date",
                "seat_category", "data_classification",
            }.issubset(student_columns))

            connection.execute(
                """
                INSERT INTO auth_users
                    (user_id, username, email, display_name, role, password_hash)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "GOV-1", "gov", "gov@example.test", "Fictional Admin",
                    "GOVERNMENT_ADMIN", "scrypt:32768:8:1$test$test",
                ),
            )
            connection.execute(
                """
                INSERT INTO dataset_import_batches
                    (batch_id, source_name, source_sha256, created_by_user_id)
                VALUES (?, ?, ?, ?)
                """,
                ("DATA-1", "fictional.csv", "a" * 64, "GOV-1"),
            )
            student_values = (
                "999123456789", "Fictional Student", "ADM-1", "2026-27", "ROLL-1",
                "REG-1", "B.E.", "Engineering", 1, "B.E. Engineering", "INST-DEMO-001",
                "Northstar Institute of Technology (Fictional)", "Tamil Nadu", "5123456789",
                "Other", "2006-01-02", "On Leave", "2026-07-01", "2030-05-31",
                "Management Quota", "FICTIONAL_DEMO_DATA", "DATA-1",
            )
            connection.execute(
                """
                INSERT INTO dataset_student_records (
                    simulated_apaar_id, student_name, admission_number, academic_year,
                    roll_number, registration_number, degree, department, semester,
                    course_name, institution_id, college_name, state, phone_number,
                    gender, date_of_birth, enrolment_status, enrolment_start_date,
                    enrolment_end_date, seat_category, data_classification, dataset_batch_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                student_values,
            )
            persisted_source_values = connection.execute(
                "SELECT enrolment_status, seat_category FROM dataset_student_records "
                "WHERE simulated_apaar_id = ?",
                ("999123456789",),
            ).fetchone()
            self.assertEqual(persisted_source_values, ("On Leave", "Management Quota"))

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO auth_users "
                    "(user_id, username, email, display_name, role, password_hash) "
                    "VALUES ('BAD-1', 'bad', 'bad@example.test', 'Bad', "
                    "'COLLEGE_ADMIN', 'plaintext-password')"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO auth_users "
                    "(user_id, username, email, display_name, role, password_hash) "
                    "VALUES ('BAD-2', 'bad2', 'bad2@example.test', 'Bad', "
                    "'COLLEGE_ADMIN', 'scrypt:32768:8:1$test$test')"
                )

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO dataset_student_records "
                    "(simulated_apaar_id, student_name, admission_number, academic_year, "
                    "roll_number, registration_number, degree, department, semester, course_name, "
                    "institution_id, college_name, state, phone_number, gender, date_of_birth, "
                    "enrolment_status, enrolment_start_date, seat_category, data_classification, "
                    "dataset_batch_id) "
                    "VALUES ('123456789012', 'Bad', 'ADM-2', '2026-27', 'ROLL-2', 'REG-2', "
                    "'B.E.', 'Engineering', 1, 'B.E. Engineering', 'NO-INSTITUTION', 'Bad', "
                    "'Tamil Nadu', '5123456789', 'Other', '2006-01-02', 'Active', "
                    "'2026-07-01', 'General Merit', 'FICTIONAL_DEMO_DATA', 'DATA-1')"
                )

    def test_default_database_constant_points_to_expected_project_file(self):
        self.assertEqual(
            DEFAULT_DATABASE_PATH.name,
            "apaar_connect_demo.sqlite3",
        )


if __name__ == "__main__":
    unittest.main()