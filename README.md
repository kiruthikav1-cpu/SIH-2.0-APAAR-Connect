# EduVeritas — APAAR-Based Student Data Verification and Admission Monitoring Platform

**Trustworthy Student Records. Transparent Admissions.**

EduVeritas is a local demonstration platform for fictional student records,
CSV data-quality validation, human-reviewed cross-institution alerts, and
admission monitoring. It uses the project's existing HTML/CSS/JavaScript,
Flask, and SQLite implementation.

Original official problem statement:

> Development of an APAAR ID-Based Student Data Management and Verification Platform for AICTE-Approved Institutions.

This project title reflects the problem statement; it does not indicate official
AICTE approval, government partnership, APAAR verification, or live government
integration. The demo uses simulated identifier-format checks only.

The existing HTML/CSS/JavaScript application is served by a small Flask app and
uses the existing SQLite database for college CSV upload validation. Existing
browser `localStorage` records remain separate from the CSV upload batches.

## Demo-data safeguards

- Every person, institution, identifier, and intake limit in the seed set is fictional.
- `SIM-AP-######` values are simulated identifiers only. They do not prove identity
  and are not connected to APAAR or any government service.
- Duplicate and overlapping-enrolment alerts are review prompts, not fraud findings.
- Approved seats are configured independently for `REGULAR`, `SUPERNUMERARY`,
  `NRI`, `OCI`, and `FN`; every seeded limit is labelled fictional.
- Setup creates missing tables and inserts stable seed IDs with `INSERT OR IGNORE`.
  It does not drop tables, clear records, or overwrite rows that already exist.
- CSV uploads preserve original row values in the existing SQLite database.
  Validation findings and raw uploaded rows are linked to an upload batch and
  written together in one transaction. Invalid rows are not inserted into the
  student enrolment table.
- An identical file uploaded again by the same college returns the saved report
  instead of creating another batch.
- Eligible rows can be explicitly imported from the validation result page.
  Rows with blocking errors are rejected; warning-only rows are imported with
  their warning findings retained. Imported rows reference the upload batch and
  receive stable record IDs so the same batch cannot be imported twice.
- Admission monitoring counts active records by institution, programme, year,
  and seat category. Regular intake is compared only with active `REGULAR` rows;
  other categories remain separately counted. The near-limit percentage is a
  configurable demo threshold, not an official AICTE rule.
- On import, the app checks the central enrolments for normalized matching
  simulated identifiers across institutions with overlapping active date
  intervals. Open end dates are treated as ongoing; inactive and completed
  records, same-institution pairs, and pairs with missing start dates are
  excluded. Alerts are idempotent and provide `Pending`, `Clarification
  Requested`, `Legitimate`, and `Confirmed Error` reviewer decisions with notes
  recorded in review history. They are potential conflicts, not proof of fraud.

## Run locally on Windows

1. Open the existing project folder in VS Code and open its integrated terminal.
2. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, use Command Prompt:

   ```bat
   .venv\Scripts\activate.bat
   ```

3. Install the backend dependency:

   ```powershell
   py -m pip install -r requirements.txt
   ```

4. Create the SQLite database and fictional data:

   ```powershell
   py database.py
   ```

   This creates `instance\apaar_connect_demo.sqlite3`. Run the setup command again
   to verify that the stable demo seed is not duplicated.

5. Start the local application and API:

   ```powershell
   py app.py
   ```

6. Open the existing app and sign in with the demo account:

   - `http://127.0.0.1:5000/login.html`
   - Email: `demo@sih.local`
   - Password: `SIHdemo2026`

   Go to **Data Quality → College CSV upload**. The selected college must match
   the institution value in each CSV row by institution ID, code, or exact
   registered name. Review the valid, warning-only, and rejected counts, then
   explicitly confirm **Import eligible rows**. Imported records use a generic
   fictional display label because the CSV format does not include a student
   name; original CSV values are preserved in the upload records.

   The Dashboard's **Admission-limit monitoring** panel shows database-derived
   active counts, intake percentage, remaining seats, possible excess,
   contributing regular record IDs, and separately counted non-regular
   categories. Use its form to configure a fictional regular intake limit for
   an institution, programme, and year, plus a near-limit demo threshold.
   `Within Limit` means below the configured warning threshold; `Near Limit`
   means at/above the threshold but not over; `Possible Excess` means active
   regular enrolment exceeds the configured intake. The central database
   overview also displays live upload and conflict-review counts.

   Open **Corrections & Review → Cross-institution enrolment alerts** to run a
   fresh scan, inspect masked identifiers and date/programme details, and save a
   decision and note. A saved CSV import runs this check automatically.

7. The UTF-8 CSV must contain these exact column names (case and surrounding
   whitespace are ignored):

   ```text
   simulated_apaar_id,institution,programme,academic_year,enrolment_status,enrolment_start_date,enrolment_end_date,seat_category
   ```

   The end-date column is required, but its value may be blank. Other listed
   values are required. Dates use `YYYY-MM-DD`; supported statuses are `ACTIVE`,
   `INACTIVE`, and `COMPLETED`; supported seat categories are `REGULAR`,
   `SUPERNUMERARY`, `NRI`, `OCI`, and `FN`. Maximum upload size is 5 MB.

   The default simulated-ID demo rule is `SIM-AP-[0-9]{6}`. It can be changed
   for local testing with the `APAAR_CONNECT_SIMULATED_ID_PATTERN` environment
   variable. This regular-expression format check is not official APAAR
   verification or identity verification. Repeated values produce review
   warnings and are never called fraud.

8. The Flask app also provides these local endpoints:

   - `http://127.0.0.1:5000/api/health`
   - `http://127.0.0.1:5000/api/upload-config`
   - `http://127.0.0.1:5000/api/institutions`
   - `http://127.0.0.1:5000/api/enrolments`
   - `http://127.0.0.1:5000/api/validation-results`
   - `http://127.0.0.1:5000/api/conflict-alerts`
   - `http://127.0.0.1:5000/api/admission-monitoring`
   - `http://127.0.0.1:5000/api/conflicts`
   - `http://127.0.0.1:5000/api/dashboard-summary`

   The CSV API is `POST /api/uploads`; saved reports can be fetched at
   `GET /api/uploads/<batch_id>`. Import a saved batch with
   `POST /api/uploads/<batch_id>/import`. Configure demo intake through
   `POST /api/admission-monitoring/config`. Scan conflicts with
   `POST /api/conflicts/detect` and record a review using
   `POST /api/conflicts/<alert_id>/review`.

The app is for local demo use only. The frontend demo login is not production
authentication. Do not use real student data or expose this development server
to a network.

## Tests

The database setup and upload-workflow tests use temporary SQLite databases:

```powershell
py -m unittest -v test_database.py test_csv_upload.py test_admission_import.py test_duplicate_conflicts.py
```
