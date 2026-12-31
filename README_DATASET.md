# APAAR-Connect — Fictional Demonstration Dataset

> **FICTIONAL DEMO DATA.** This is not an official APAAR database. Every college, student, phone number and
> `simulated_apaar_id` is invented for a Smart India Hackathon prototype. The 12-digit IDs are random numbers
> that were **not** issued by any government system and must never be presented as genuine APAAR IDs.
> (They begin with `99` as a project convention to make them easy to spot, but that cannot guarantee a value
> never coincides with a real ID — never use this data alongside real records or in production.)
> Any resemblance of a college or person name to a real one is coincidental.

## 1. What is in this folder

| File | Purpose |
|---|---|
| `institutions.csv` | 500 fictional colleges (100 each: Tamil Nadu, Kerala, Andhra Pradesh, Karnataka, Telangana) |
| `students.csv` | 5,000 fictional students (exactly 10 per college) — the comprehensive master file |
| `college_upload_compatible.csv` | 5,000 rows in your **existing** upload format (exact headers, see §4) |
| `government_admin_seed.csv` | 1 Government Admin account *definition* (no password, no hash) |
| `college_admin_seed.csv` | 5 College Admin account *definitions*, one per state, each linked to a valid institution |
| `generate_dataset.py` | Reproducible generator (seed `20261027`) + validator, standard library only |
| `import_dataset.py` | Schema-aware, dry-run-first importer for your **existing** SQLite DB |
| `README_DATASET.md` | This file |

Both master CSVs carry an extra final column `data_classification` = `FICTIONAL_DEMO_DATA`.
IDs: institution `SIM-<TN|KL|AP|KA|TG>-001..100`; codes `FIC-<state>-<type>-NNN`.
Student phone numbers are 10 digits starting with `5`; Indian mobile numbers start with 6–9, so none can reach a real subscriber.

## 2. Generate and validate

Requires Python 3.8+ (standard library only).

```bash
python generate_dataset.py                    # regenerate the CSVs next to the script, then validate
python generate_dataset.py --validate-only    # validate the CSVs already on disk (no writing)
python generate_dataset.py --out ./elsewhere  # write to a different folder
```

The same seed always produces byte-identical files. The script re-reads the files from disk and checks:
500 institutions; 100 per state; 5,000 students; exactly 10 per institution; unique institution IDs, codes,
names and APAAR IDs; 12-digit APAAR format; every student → institution reference (ID, name, state);
required fields; `YYYY-MM-DD` dates and date ordering; positive integer semesters; admission / roll /
registration numbers unique within each institution; exact upload-CSV headers and row-by-row consistency with
`students.csv`; admin seeds (1 government, ≥5 college admins covering every state, valid institution links,
no password/hash/secret columns). It prints a summary and **exits with code 1 if any check fails**.

## 3. Student data model (consistency rules)

* Academic year is `2026-27` for everyone; semesters are the odd semesters that start the 2026-27 term
  (1, 3, 5, …) and never exceed the programme length.
* `enrolment_start_date` = the year the student would have joined for that semester; `enrolment_end_date` = 31 May after the nominal programme duration.
* Programmes match institution type (e.g. B.E./B.Tech. at Engineering Colleges, B.Sc./B.Com./BCA at Arts & Science, MBA/BBA at Management Institutes, B.Pharm./M.Pharm., LL.B., B.Ed./M.Ed., Diploma, B.Sc. Nursing).
* `enrolment_status` ∈ `Active` (~92%), `On Leave`, `Discontinued`. `seat_category` ∈ `General Merit, OBC, SC, ST, EWS, Management Quota`.
  **If your app only accepts specific status/category values, check them first** (see §4) and adjust the constants at the top of `generate_dataset.py`.

## 4. The existing upload format (`college_upload_compatible.csv`)

Headers, in this exact order (unchanged):

```
simulated_apaar_id,institution,programme,academic_year,enrolment_status,enrolment_start_date,enrolment_end_date,seat_category
```

| Existing upload column | Taken from `students.csv` |
|---|---|
| `simulated_apaar_id` | `simulated_apaar_id` |
| `institution` | `college_name` (the institution **name**, not the ID; names are unique in this dataset) |
| `programme` | `course_name` |
| `academic_year` | `academic_year` |
| `enrolment_status` | `enrolment_status` |
| `enrolment_start_date` | `enrolment_start_date` |
| `enrolment_end_date` | `enrolment_end_date` |
| `seat_category` | `seat_category` |

**Not carried by the upload format:** `student_name`, `admission_number`, `roll_number`, `registration_number`, `degree`,
`department`, `semester`, `institution_id`, `state`, `phone_number`, `gender`, `date_of_birth`.
I have not seen your application code, so I **cannot say** whether uploading this file populates any of those
fields; assume it does not unless your upload handler explicitly reads them. Also note: the upload's `institution`
column must match whatever your app resolves institutions by (name vs. ID) — if your institutions table does
not contain these 500 names, rows may be rejected. Import the master data (§5) first, or test with a small slice.

## 5. Importing into your existing SQLite database

`import_dataset.py` does **not** assume your schema and never touches anything unless you pass `--apply`.

### 5.1 Point it at the database your app really uses
Provide the path explicitly — there is no default, and a missing file is an error (it will never create a new database):

```bash
# Windows (cmd)           set APAAR_DB_PATH=C:\path\to\project\instance\apaar.db
# Windows (PowerShell)    $env:APAAR_DB_PATH = "C:\path\to\project\instance\apaar.db"
# macOS / Linux           export APAAR_DB_PATH=/path/to/project/instance/apaar.db
# or per command:         python import_dataset.py --db /path/to/apaar.db ...
```

To find the right file, search your Flask project for `sqlite3.connect(`, `DATABASE`, or `SQLALCHEMY_DATABASE_URI`
(e.g. `sqlite:///apaar.db` — with Flask-SQLAlchemy a relative path usually lives in the `instance/` folder). Use the same file the running app uses.
**Stop the Flask app, or at least make sure nothing is writing, while you import.**

### 5.2 Inspect your schema (read-only)
```bash
python import_dataset.py --inspect
```

### 5.3 Create and edit a mapping file
```bash
python import_dataset.py --write-mapping-template import_mapping.json
```
Edit `import_mapping.json` so each `table` and each `"csv_column": "db_column"` pair matches your real tables
(delete CSV columns your table lacks). Optional `constants` write fixed values into extra columns (e.g. a data-source flag).
`students.institution_link` controls how a student is tied to a college: `natural` stores the `institution_id` text;
`lookup` stores another column of the institutions table (e.g. an integer `id`).

### 5.4 Dry run (default — writes nothing)
```bash
python import_dataset.py --mapping import_mapping.json
```
It validates the dataset, checks the mapping against your schema (and **stops with a list of problems if the schema
is incompatible** — e.g. missing columns, or NOT NULL columns your mapping does not fill), then reports how many
rows *would* be inserted, skipped or conflicting.

### 5.5 Real import
```bash
python import_dataset.py --mapping import_mapping.json --apply
```
* Makes a timestamped backup copy next to the database first (`--no-backup` disables; not recommended).
* One transaction, parameterised SQL, INSERT only — existing rows are never updated or deleted.
* Existing key + identical values → **skipped**. Existing key + different values, a unique-constraint clash, a missing/conflicting parent institution → **conflict** (left untouched).
* If any conflicts exist the whole transaction is **rolled back** (exit code 2) unless you add `--skip-conflicts`.
* A foreign-key check runs before commit; new violations roll everything back.
* Running it twice is safe: the second run skips everything already present.

### 5.6 Admin accounts
`government_admin_seed.csv` and `college_admin_seed.csv` hold account **definitions only** (`credential_setup = SET_AT_IMPORT_TIME`).
The importer deliberately does not load them: no passwords or hashes are created. Create these users through your
application's own registration / password-hashing code (e.g. Werkzeug's `generate_password_hash`) with passwords you choose and keep private,
and reuse nothing from this dataset in production.

### 5.7 Restoring
If you ever need to undo an import, stop the app and copy the `*.backup-YYYYMMDD-HHMMSS` file over the database.

## 6. Quick sanity checks after import
```sql
SELECT state, COUNT(*) FROM institutions GROUP BY state;     -- adjust names to your schema
SELECT COUNT(*) FROM students;
```
(Counts include any rows that already existed in your database.)

Nothing in this package modifies your project files or database on its own.
