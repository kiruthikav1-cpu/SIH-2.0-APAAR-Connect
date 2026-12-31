"""Fictional CSV upload and validation workflow tests."""

import csv
import io
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import app as upload_app
from database import connect_database, initialize_database


class CsvUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_directory.name) / "demo.sqlite3"
        initialize_database(self.database_path)
        self.original_database_path = upload_app.DATABASE_PATH
        upload_app.DATABASE_PATH = self.database_path
        upload_app.app.config["TESTING"] = True
        self.client = upload_app.app.test_client()

    def tearDown(self):
        upload_app.DATABASE_PATH = self.original_database_path
        upload_app.app.config["TESTING"] = False
        self.temp_directory.cleanup()

    def make_csv(self, rows, headers=None):
        headers = headers or list(upload_app.REQUIRED_COLUMNS)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        return output.getvalue().encode("utf-8")

    def valid_row(self, **overrides):
        row = {
            "simulated_apaar_id": "SIM-AP-123456",
            "institution": "DEMO-NIT-001",
            "programme": "B.Tech Computer Science",
            "academic_year": "2026-27",
            "enrolment_status": "ACTIVE",
            "enrolment_start_date": "2026-07-01",
            "enrolment_end_date": "",
            "seat_category": "REGULAR",
        }
        row.update(overrides)
        return [row[column] for column in upload_app.REQUIRED_COLUMNS]

    def upload(self, contents, filename="fictional-students.csv"):
        return self.client.post(
            "/api/uploads",
            data={
                "institution_id": "INST-DEMO-001",
                "file": (io.BytesIO(contents), filename),
            },
            content_type="multipart/form-data",
        )

    def test_valid_row_is_saved_with_a_valid_result(self):
        response = self.upload(self.make_csv([self.valid_row()]))

        self.assertEqual(response.status_code, 201)
        result = response.get_json()
        self.assertEqual(result["summary"]["total_rows"], 1)
        self.assertEqual(result["summary"]["valid_rows"], 1)
        self.assertEqual(result["results"][0]["severity"], "VALID")
        self.assertIn("batch_id", result)

        with closing(connect_database(self.database_path)) as connection:
            stored = connection.execute(
                """
                SELECT severity FROM csv_validation_results
                WHERE batch_id = ?
                """,
                (result["batch_id"],),
            ).fetchone()
            raw = connection.execute(
                "SELECT raw_values_json FROM csv_upload_rows WHERE batch_id = ?",
                (result["batch_id"],),
            ).fetchone()
        self.assertEqual(stored["severity"], "VALID")
        self.assertEqual(json.loads(raw["raw_values_json"])["simulated_apaar_id"], "SIM-AP-123456")

    def test_missing_and_invalid_simulated_ids_are_reported(self):
        missing = self.valid_row(simulated_apaar_id="")
        invalid = self.valid_row(simulated_apaar_id="NOT-A-REAL-ID")
        result = self.upload(self.make_csv([missing, invalid])).get_json()
        issue_names = [entry["issue"] for entry in result["results"]]

        self.assertIn("Missing simulated APAAR ID", issue_names)
        self.assertIn("Invalid simulated ID format", issue_names)
        self.assertEqual(result["summary"]["rows_with_errors"], 2)
        self.assertIn("not official APAAR verification", " ".join(
            entry["explanation"] for entry in result["results"]
        ))

    def test_missing_required_values_and_unsupported_enrolment_values(self):
        row = self.valid_row(
            institution="",
            programme="",
            academic_year="",
            enrolment_status="WAITLISTED",
            enrolment_start_date="",
            seat_category="UNLISTED",
        )
        result = self.upload(self.make_csv([row])).get_json()
        issues = {(entry["field"], entry["issue"]) for entry in result["results"]}

        self.assertIn(("institution", "Missing required field"), issues)
        self.assertIn(("programme", "Missing required field"), issues)
        self.assertIn(("academic_year", "Missing required field"), issues)
        self.assertIn(("enrolment_status", "Unsupported enrolment status"), issues)
        self.assertIn(("enrolment_start_date", "Missing required field"), issues)
        self.assertIn(("seat_category", "Unsupported seat category"), issues)
        self.assertEqual(result["summary"]["rows_with_errors"], 1)

    def test_repeated_id_is_a_warning_not_a_fraud_finding(self):
        contents = self.make_csv([
            self.valid_row(),
            self.valid_row(enrolment_start_date="2026-08-01"),
        ])
        result = self.upload(contents).get_json()
        warnings = [entry for entry in result["results"] if entry["severity"] == "WARNING"]

        self.assertEqual(result["summary"]["repeated_ids"], 1)
        self.assertEqual(result["summary"]["rows_with_warnings"], 2)
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all("not a fraud finding" in item["explanation"] for item in warnings))

    def test_missing_required_column_is_clear_and_not_saved(self):
        headers = [header for header in upload_app.REQUIRED_COLUMNS if header != "academic_year"]
        response = self.upload(self.make_csv([[self.valid_row()[upload_app.REQUIRED_COLUMNS.index(col)] for col in headers]], headers))

        self.assertEqual(response.status_code, 400)
        self.assertIn("academic_year", response.get_json()["missing_columns"])
        with closing(connect_database(self.database_path)) as connection:
            upload_count = connection.execute("SELECT COUNT(*) FROM csv_uploads").fetchone()[0]
        self.assertEqual(upload_count, 0)

    def test_invalid_date_and_end_before_start_are_reported(self):
        invalid = self.valid_row(enrolment_start_date="2026-02-30")
        reversed_dates = self.valid_row(
            enrolment_start_date="2026-08-01",
            enrolment_end_date="2026-07-01",
        )
        result = self.upload(self.make_csv([invalid, reversed_dates])).get_json()
        issues = {(entry["row_number"], entry["issue"]) for entry in result["results"]}

        self.assertIn((2, "Invalid date"), issues)
        self.assertIn((3, "End date is earlier than start date"), issues)
        self.assertEqual(result["summary"]["rows_with_errors"], 2)

    def test_empty_and_header_only_csv_are_rejected(self):
        empty_response = self.upload(b"")
        header_only_response = self.upload(self.make_csv([]))

        self.assertEqual(empty_response.status_code, 400)
        self.assertIn("empty", empty_response.get_json()["error"].lower())
        self.assertEqual(header_only_response.status_code, 400)
        self.assertIn("no student rows", header_only_response.get_json()["error"].lower())

    def test_unreadable_and_missing_files_are_reported(self):
        unreadable_response = self.upload(b"\xff\xfe\x00")
        missing_file_response = self.client.post(
            "/api/uploads",
            data={"institution_id": "INST-DEMO-001"},
            content_type="multipart/form-data",
        )

        self.assertEqual(unreadable_response.status_code, 400)
        self.assertIn("unreadable", unreadable_response.get_json()["error"].lower())
        self.assertEqual(missing_file_response.status_code, 400)
        self.assertIn("choose a csv file", missing_file_response.get_json()["error"].lower())

    def test_same_file_is_not_processed_twice_and_values_are_preserved(self):
        row = self.valid_row(simulated_apaar_id=" SIM-AP-123456 ")
        contents = self.make_csv([row])
        first_response = self.upload(contents)
        second_response = self.upload(contents, "renamed-file.csv")

        self.assertEqual(first_response.status_code, 201)
        self.assertEqual(second_response.status_code, 200)
        first = first_response.get_json()
        second = second_response.get_json()
        self.assertEqual(first["batch_id"], second["batch_id"])
        self.assertFalse(first["already_processed"])
        self.assertTrue(second["already_processed"])
        with closing(connect_database(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM csv_uploads").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM csv_upload_rows").fetchone()[0], 1)
            stored_values = connection.execute(
                "SELECT raw_values_json FROM csv_upload_rows WHERE batch_id = ?",
                (first["batch_id"],),
            ).fetchone()[0]
        self.assertEqual(json.loads(stored_values)["simulated_apaar_id"], " SIM-AP-123456 ")

    def test_failed_persistence_rolls_back_the_entire_upload(self):
        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TRIGGER fail_csv_findings
                BEFORE INSERT ON csv_validation_results
                BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END
                """
            )
            connection.commit()

        response = self.upload(self.make_csv([self.valid_row(simulated_apaar_id="")]))

        self.assertEqual(response.status_code, 500)
        with closing(connect_database(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM csv_uploads").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM csv_upload_rows").fetchone()[0], 0)
            batch_count = connection.execute(
                "SELECT COUNT(*) FROM demo_upload_batches WHERE batch_id LIKE 'UPLOAD-%'"
            ).fetchone()[0]
        self.assertEqual(batch_count, 0)


if __name__ == "__main__":
    unittest.main()
