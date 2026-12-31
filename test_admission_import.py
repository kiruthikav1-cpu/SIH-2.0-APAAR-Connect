"""Import and admission monitoring tests using fictional CSV data."""

import csv
import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import app as upload_app
from database import connect_database, initialize_database


class AdmissionImportTests(unittest.TestCase):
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

    def csv_content(self, rows):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(upload_app.REQUIRED_COLUMNS)
        for index, values in enumerate(rows, start=1):
            writer.writerow({
                "simulated_apaar_id": f"SIM-AP-{index:06d}",
                "institution": "DEMO-NIT-001",
                "programme": "Demo Admission Test",
                "academic_year": "2030-31",
                "enrolment_status": "ACTIVE",
                "enrolment_start_date": "2030-07-01",
                "enrolment_end_date": "",
                "seat_category": "REGULAR",
                **values,
            }[column] for column in upload_app.REQUIRED_COLUMNS)
        return output.getvalue().encode("utf-8")

    def upload(self, content, filename):
        return self.client.post(
            "/api/uploads",
            data={
                "institution_id": "INST-DEMO-001",
                "file": (io.BytesIO(content), filename),
            },
            content_type="multipart/form-data",
        )

    def save_limit(self, approved, programme="Demo Admission Test", threshold=80):
        return self.client.post(
            "/api/admission-monitoring/config",
            json={
                "institution_id": "INST-DEMO-001",
                "programme": programme,
                "academic_year": "2030-31",
                "approved_regular_seats": approved,
                "near_limit_percent": threshold,
            },
        )

    def test_valid_import_rejects_blocking_errors_and_preserves_warning_rows(self):
        content = self.csv_content([
            {"simulated_apaar_id": "SIM-AP-555555"},
            {"simulated_apaar_id": "SIM-AP-444444"},
            {"simulated_apaar_id": "SIM-AP-444444"},
            {"simulated_apaar_id": ""},
        ])
        upload = self.upload(content, "fictional-import.csv")
        self.assertEqual(upload.status_code, 201)
        batch_id = upload.get_json()["batch_id"]

        imported = self.client.post(f"/api/uploads/{batch_id}/import")
        self.assertEqual(imported.status_code, 201)
        result = imported.get_json()
        self.assertEqual(result["imported_rows"], 3)
        self.assertEqual(result["warning_only_rows"], 2)
        self.assertEqual(result["rejected_rows"], 1)

        with closing(connect_database(self.database_path)) as connection:
            records = connection.execute(
                """
                SELECT e.record_id, e.institution_id, e.batch_id,
                       e.seat_category, imported.row_number, uploaded.has_warnings
                FROM student_enrolments AS e
                JOIN csv_imported_enrolments AS imported
                  ON imported.record_id = e.record_id
                JOIN csv_upload_rows AS uploaded
                  ON uploaded.batch_id = imported.batch_id
                 AND uploaded.row_number = imported.row_number
                WHERE imported.batch_id = ?
                ORDER BY imported.row_number
                """,
                (batch_id,),
            ).fetchall()
            imported_batch = connection.execute(
                "SELECT * FROM csv_import_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
        self.assertEqual(len(records), 3)
        self.assertTrue(all(row["institution_id"] == "INST-DEMO-001" for row in records))
        self.assertTrue(all(row["batch_id"] == batch_id for row in records))
        self.assertEqual(sum(row["has_warnings"] for row in records), 2)
        self.assertEqual(imported_batch["rejected_rows"], 1)

    def test_importing_a_batch_twice_is_idempotent(self):
        upload = self.upload(self.csv_content([{}]), "idempotent.csv")
        batch_id = upload.get_json()["batch_id"]

        first = self.client.post(f"/api/uploads/{batch_id}/import")
        second = self.client.post(f"/api/uploads/{batch_id}/import")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.get_json()["already_imported"])
        self.assertEqual(first.get_json()["imported_rows"], second.get_json()["imported_rows"])
        with closing(connect_database(self.database_path)) as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM csv_imported_enrolments WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()[0], 1)

    def test_empty_eligible_import_is_also_recorded_as_processed(self):
        upload = self.upload(
            self.csv_content([{"simulated_apaar_id": ""}]),
            "all-rejected.csv",
        )
        batch_id = upload.get_json()["batch_id"]

        first = self.client.post(f"/api/uploads/{batch_id}/import")
        second = self.client.post(f"/api/uploads/{batch_id}/import")

        self.assertEqual(first.get_json()["imported_rows"], 0)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.get_json()["already_imported"])
        self.assertEqual(second.get_json()["rejected_rows"], 1)

    def test_admission_statuses_and_non_regular_categories(self):
        upload = self.upload(self.csv_content([
            {"simulated_apaar_id": "SIM-AP-101001"},
            {"simulated_apaar_id": "SIM-AP-101002"},
            {"simulated_apaar_id": "SIM-AP-101003", "seat_category": "SUPERNUMERARY"},
        ]), "admission-counts.csv")
        batch_id = upload.get_json()["batch_id"]
        imported = self.client.post(f"/api/uploads/{batch_id}/import")
        self.assertEqual(imported.status_code, 201)

        below = self.save_limit(3).get_json()
        below_group = next(
            group for group in below["groups"]
            if group["programme"] == "Demo Admission Test"
        )
        self.assertEqual(below_group["active_regular_enrolments"], 2)
        self.assertEqual(below_group["remaining_regular_seats"], 1)
        self.assertEqual(below_group["status"], "Within Limit")
        self.assertEqual(below_group["intake_used_percent"], 66.7)
        self.assertEqual(below_group["seat_categories"]["SUPERNUMERARY"]["count"], 1)
        self.assertEqual(len(below_group["regular_record_ids"]), 2)

        exact = self.save_limit(2).get_json()
        exact_group = next(
            group for group in exact["groups"]
            if group["programme"] == "Demo Admission Test"
        )
        self.assertEqual(exact_group["status"], "Near Limit")
        self.assertEqual(exact_group["remaining_regular_seats"], 0)

        excess = self.save_limit(1).get_json()
        excess_group = next(
            group for group in excess["groups"]
            if group["programme"] == "Demo Admission Test"
        )
        self.assertEqual(excess_group["status"], "Possible Excess")
        self.assertEqual(excess_group["possible_excess"], 1)
        self.assertEqual(excess_group["active_regular_enrolments"], 2)

    def test_configured_near_limit_threshold_applies_below_full_capacity(self):
        upload = self.upload(self.csv_content([
            {"simulated_apaar_id": "SIM-AP-121201"},
            {"simulated_apaar_id": "SIM-AP-121202"},
        ]), "near-limit.csv")
        self.client.post(f"/api/uploads/{upload.get_json()['batch_id']}/import")

        monitoring = self.save_limit(4, threshold=50).get_json()
        group = next(
            group for group in monitoring["groups"]
            if group["programme"] == "Demo Admission Test"
        )

        self.assertEqual(group["intake_used_percent"], 50.0)
        self.assertEqual(group["status"], "Near Limit")

    def test_zero_intake_with_no_regular_enrolments_is_within_limit(self):
        configured = self.save_limit(0).get_json()
        group = next(
            group for group in configured["groups"]
            if group["programme"] == "Demo Admission Test"
        )

        self.assertEqual(group["active_regular_enrolments"], 0)
        self.assertEqual(group["status"], "Within Limit")

    def test_failed_import_transaction_leaves_no_partial_records(self):
        upload = self.upload(self.csv_content([
            {"simulated_apaar_id": "SIM-AP-333331"},
            {"simulated_apaar_id": "SIM-AP-333332"},
        ]), "rollback-import.csv")
        batch_id = upload.get_json()["batch_id"]
        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TRIGGER fail_second_import
                BEFORE INSERT ON student_enrolments
                WHEN NEW.batch_id LIKE 'UPLOAD-%'
                BEGIN SELECT RAISE(ABORT, 'simulated import failure'); END
                """
            )
            connection.commit()

        response = self.client.post(f"/api/uploads/{batch_id}/import")

        self.assertEqual(response.status_code, 400)
        self.assertIn("No rows", response.get_json()["error"])
        with closing(connect_database(self.database_path)) as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM student_enrolments WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM csv_imported_enrolments WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM csv_import_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
