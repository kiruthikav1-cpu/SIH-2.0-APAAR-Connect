"""Cross-institution duplicate-enrolment detection and review tests."""

import csv
import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import app as upload_app
from database import connect_database, initialize_database


class DuplicateConflictTests(unittest.TestCase):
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

    def insert_enrolment(
        self, record_id, simulated_id, institution_id, batch_id,
        start_date, end_date=None, status="ACTIVE", programme="B.Tech Demo",
        academic_year="2030-31",
    ):
        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                """
                INSERT INTO student_enrolments
                    (record_id, simulated_apaar_id, institution_id, batch_id,
                     demo_display_name, programme, academic_year,
                     enrolment_start_date, enrolment_end_date, active_status,
                     seat_category)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'REGULAR')
                """,
                (
                    record_id, simulated_id, institution_id, batch_id,
                    f"Fictional {record_id}", programme, academic_year,
                    start_date, end_date, status,
                ),
            )
            connection.commit()

    def detect(self):
        return self.client.post("/api/conflicts/detect")

    def alerts_for(self, first, second):
        response = self.client.get("/api/conflicts")
        self.assertEqual(response.status_code, 200)
        pair = {first, second}
        return [
            alert for alert in response.get_json()["alerts"]
            if {alert["record_a_id"], alert["record_b_id"]} == pair
        ]

    def test_normalized_id_overlapping_open_interval_and_review_notes(self):
        self.insert_enrolment(
            "ENR-CROSS-A", " SIM-AP-987654 ", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01",
        )
        self.insert_enrolment(
            "ENR-CROSS-B", "sim-ap-987654", "INST-DEMO-002",
            "BATCH-DEMO-002", "2030-12-31",
            programme="B.E. Alternate", academic_year="2031-32",
        )

        detected = self.detect()
        self.assertEqual(detected.status_code, 200)
        matches = self.alerts_for("ENR-CROSS-A", "ENR-CROSS-B")
        self.assertEqual(len(matches), 1)
        alert = matches[0]
        self.assertIn("Potential cross-institution overlap", alert["reason"])
        self.assertIn("2030-01-01 to open-ended", alert["reason"])
        self.assertIn("B.E. Alternate", alert["reason"])
        self.assertIn("not proof of fraud", alert["reason"])
        self.assertEqual(alert["masked_simulated_id"], "…54")

        repeated = self.detect().get_json()
        self.assertEqual(repeated["new_alerts"], 0)
        self.assertEqual(len(self.alerts_for("ENR-CROSS-A", "ENR-CROSS-B")), 1)

        for decision in (
            "Clarification Requested",
            "Legitimate",
            "Confirmed Error",
        ):
            response = self.client.post(
                f"/api/conflicts/{alert['alert_id']}/review",
                json={"decision": decision, "note": f"Fictional review note: {decision}"},
            )
            self.assertEqual(response.status_code, 200)
            reviewed = response.get_json()["alert"]
            self.assertEqual(reviewed["decision"], decision)
            self.assertIn(decision, reviewed["reviewer_note"])
            self.assertEqual(len(reviewed["history"]), (
                1 if decision == "Clarification Requested"
                else 2 if decision == "Legitimate" else 3
            ))

    def test_nonoverlapping_intervals_are_not_flagged(self):
        self.insert_enrolment(
            "ENR-DATE-A", "SIM-AP-777701", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01", "2030-06-30",
        )
        self.insert_enrolment(
            "ENR-DATE-B", "SIM-AP-777701", "INST-DEMO-002",
            "BATCH-DEMO-002", "2030-07-01",
        )

        self.detect()

        self.assertEqual(self.alerts_for("ENR-DATE-A", "ENR-DATE-B"), [])

    def test_same_institution_inactive_and_completed_records_are_excluded(self):
        self.insert_enrolment(
            "ENR-SAME-A", "SIM-AP-777702", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01",
        )
        self.insert_enrolment(
            "ENR-SAME-B", "SIM-AP-777702", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01",
        )
        self.insert_enrolment(
            "ENR-INACTIVE", "SIM-AP-777703", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01", status="INACTIVE",
        )
        self.insert_enrolment(
            "ENR-COMPLETED", "SIM-AP-777703", "INST-DEMO-002",
            "BATCH-DEMO-002", "2030-01-01", status="COMPLETED",
        )

        self.detect()

        self.assertEqual(self.alerts_for("ENR-SAME-A", "ENR-SAME-B"), [])
        self.assertEqual(self.alerts_for("ENR-INACTIVE", "ENR-COMPLETED"), [])

    def test_open_ended_dates_and_inclusive_overlap_boundary(self):
        self.insert_enrolment(
            "ENR-OPEN-A", "SIM-AP-777704", "INST-DEMO-001",
            "BATCH-DEMO-001", "2030-01-01", "2030-06-30",
        )
        self.insert_enrolment(
            "ENR-OPEN-B", "SIM-AP-777704", "INST-DEMO-002",
            "BATCH-DEMO-002", "2030-06-30",
        )
        self.insert_enrolment(
            "ENR-MISSING-START", "SIM-AP-777705", "INST-DEMO-001",
            "BATCH-DEMO-001", "",
        )
        self.insert_enrolment(
            "ENR-MISSING-START-OTHER", "SIM-AP-777705", "INST-DEMO-002",
            "BATCH-DEMO-002", "2030-01-01",
        )

        self.detect()

        self.assertEqual(len(self.alerts_for("ENR-OPEN-A", "ENR-OPEN-B")), 1)
        self.assertEqual(self.alerts_for("ENR-MISSING-START", "ENR-MISSING-START-OTHER"), [])

    def test_dashboard_metrics_reflect_csv_import_and_conflict_state(self):
        rows = []
        for identifier in ("SIM-AP-777706", "SIM-AP-777706"):
            rows.append([
                identifier, "DEMO-NIT-001", "Dashboard Demo", "2030-31",
                "ACTIVE", "2030-01-01", "", "REGULAR",
            ])
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(upload_app.REQUIRED_COLUMNS)
        writer.writerows(rows)
        upload = self.client.post(
            "/api/uploads",
            data={
                "institution_id": "INST-DEMO-001",
                "file": (io.BytesIO(output.getvalue().encode("utf-8")), "dashboard.csv"),
            },
            content_type="multipart/form-data",
        )
        batch_id = upload.get_json()["batch_id"]
        imported = self.client.post(f"/api/uploads/{batch_id}/import")
        self.assertEqual(imported.status_code, 201)

        with closing(connect_database(self.database_path)) as connection:
            connection.execute(
                """
                UPDATE student_enrolments
                SET simulated_apaar_id = ' SIM-AP-777706 '
                WHERE batch_id = ? AND record_id LIKE '%R00002'
                """,
                (batch_id,),
            )
            connection.execute(
                """
                UPDATE student_enrolments
                SET institution_id = 'INST-DEMO-002', batch_id = 'BATCH-DEMO-002'
                WHERE batch_id = ? AND record_id LIKE '%R00003'
                """,
                (batch_id,),
            )
            connection.commit()

        detection = self.detect()
        self.assertGreaterEqual(detection.get_json()["new_alerts"], 1)
        summary = self.client.get("/api/dashboard-summary").get_json()
        self.assertGreaterEqual(summary["imported_enrolments"], 2)
        self.assertGreaterEqual(summary["unresolved_cross_institution_conflicts"], 1)
        self.assertGreaterEqual(summary["uploaded_warning_only_rows"], 1)


if __name__ == "__main__":
    unittest.main()
