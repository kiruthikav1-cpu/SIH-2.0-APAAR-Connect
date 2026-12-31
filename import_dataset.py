#!/usr/bin/env python3
"""
APAAR-Connect -- safe, schema-aware importer for the FICTIONAL demo dataset.

This script never assumes your database schema. You tell it (via a JSON mapping
file) which tables/columns to use; it then checks that schema and stops if
anything is incompatible.

Safety properties
-----------------
* Dry-run by default. Nothing is written unless you pass --apply.
* The database must already exist. It is opened with SQLite URI mode=ro (inspect /
  dry-run) or mode=rw (apply); a new/parallel database is never created.
* Never deletes, updates, resets or overwrites existing rows. INSERT only.
* Existing keys are detected first: identical rows are "skipped", rows with the same
  key but different values are "conflicts" (left untouched).
* One transaction (BEGIN IMMEDIATE), parameterised SQL only, foreign-key check
  before commit. Any failure => rollback.
* --apply first makes a timestamped backup copy next to the database (sqlite backup API),
  unless --no-backup is given.
* No schema migrations are run. Admin seed CSVs are NOT imported (no passwords/hashes
  are created); create admin accounts through your application's own mechanism.

Typical workflow
----------------
    set APAAR_DB_PATH=path\\to\\your.db            (or pass --db)
    python import_dataset.py --inspect
    python import_dataset.py --write-mapping-template import_mapping.json
    (edit import_mapping.json to match your real tables/columns)
    python import_dataset.py --mapping import_mapping.json            # dry run
    python import_dataset.py --mapping import_mapping.json --apply    # real import

Exit codes: 0 ok, 1 usage / schema / dataset problem, 2 conflicts blocked the import.
Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

INST_CSV = "institutions.csv"
STUDENT_CSV = "students.csv"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def die(msg: str, code: int = 1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def qi(name: str) -> str:
    """Quote an identifier. Only used on names already verified against sqlite_master/PRAGMA."""
    return '"' + name.replace('"', '""') + '"'


def norm(v) -> str:
    return "" if v is None else str(v).strip()


def connect(db_path: str, writable: bool) -> sqlite3.Connection:
    p = Path(db_path).expanduser()
    if not p.is_file():
        die(f"database file not found: {p}\n"
            "       This tool never creates a database. Point --db / APAAR_DB_PATH at the file your Flask app uses.")
    uri = f"{p.resolve().as_uri()}?mode={'rw' if writable else 'ro'}"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=30)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.Error as exc:
        die(f"cannot open database ({'read-write' if writable else 'read-only'}): {exc}")
    return conn


def list_tables(conn) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def table_info(conn, table: str) -> dict:
    rows = conn.execute(f"PRAGMA table_info({qi(table)})").fetchall()
    return {r[1]: {"type": r[2], "notnull": bool(r[3]), "default": r[4], "pk": r[5]} for r in rows}


def read_csv(path: Path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


# --------------------------------------------------------------------------- #
# Mapping template
# --------------------------------------------------------------------------- #
def template_mapping() -> dict:
    return {
        "_readme": [
            "Edit table and column names so they match YOUR existing database (see --inspect).",
            "'columns' maps CSV column -> database column. Remove CSV columns your table does not have.",
            "'constants' writes a fixed value into extra database columns (e.g. a data_source flag).",
            "students.institution_link: mode 'natural' stores the institution_id text in db_column;",
            "mode 'lookup' stores institutions.<lookup_column> (e.g. an integer id) in db_column.",
            "Keys starting with '_' are ignored.",
        ],
        "institutions": {
            "table": "institutions",
            "key_csv": "institution_id",
            "columns": {
                "institution_id": "institution_id",
                "institution_name": "institution_name",
                "state": "state",
                "district": "district",
                "institution_type": "institution_type",
                "institution_code": "institution_code",
                "academic_year": "academic_year",
                "institution_status": "institution_status",
            },
            "constants": {},
        },
        "students": {
            "table": "students",
            "key_csv": "simulated_apaar_id",
            "columns": {
                "simulated_apaar_id": "simulated_apaar_id",
                "student_name": "student_name",
                "admission_number": "admission_number",
                "academic_year": "academic_year",
                "roll_number": "roll_number",
                "registration_number": "registration_number",
                "degree": "degree",
                "department": "department",
                "semester": "semester",
                "course_name": "course_name",
                "college_name": "college_name",
                "state": "state",
                "phone_number": "phone_number",
                "gender": "gender",
                "date_of_birth": "date_of_birth",
                "enrolment_status": "enrolment_status",
                "enrolment_start_date": "enrolment_start_date",
                "enrolment_end_date": "enrolment_end_date",
                "seat_category": "seat_category",
            },
            "constants": {},
            "institution_link": {"db_column": "institution_id", "mode": "natural", "lookup_column": None},
        },
    }


# --------------------------------------------------------------------------- #
# Inspection
# --------------------------------------------------------------------------- #
def cmd_inspect(conn) -> None:
    tables = list_tables(conn)
    print(f"Tables in database ({len(tables)}):")
    for t in tables:
        info = table_info(conn, t)
        count = conn.execute(f"SELECT count(*) FROM {qi(t)}").fetchone()[0]
        print(f"\n  {t}  ({count} rows)")
        for name, c in info.items():
            flags = []
            if c["pk"]:
                flags.append("PK")
            if c["notnull"]:
                flags.append("NOT NULL")
            if c["default"] is not None:
                flags.append(f"default={c['default']}")
            print(f"    - {name:<28} {c['type'] or '':<12} {' '.join(flags)}")
        fks = conn.execute(f"PRAGMA foreign_key_list({qi(t)})").fetchall()
        for fk in fks:
            print(f"    FK: {fk[3]} -> {fk[2]}.{fk[4]}")
    print("\nNo changes were made (read-only).")


# --------------------------------------------------------------------------- #
# Mapping / schema validation
# --------------------------------------------------------------------------- #
def load_mapping(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        die(f"cannot read mapping file {path}: {exc}")
    for section in ("institutions", "students"):
        if section not in m or not isinstance(m[section], dict):
            die(f"mapping is missing the '{section}' section")
        m[section].setdefault("constants", {})
    return m


def check_section(conn, label: str, spec: dict, headers: list[str], tables: list[str]) -> list[str]:
    errs: list[str] = []
    table = spec.get("table")
    if table not in tables:
        return [f"{label}: table {table!r} does not exist in the database (tables: {', '.join(tables) or 'none'})"]
    info = table_info(conn, table)
    columns = spec.get("columns") or {}
    if not columns:
        errs.append(f"{label}: 'columns' mapping is empty")
    for csv_col, db_col in columns.items():
        if csv_col not in headers:
            errs.append(f"{label}: CSV column {csv_col!r} not found in CSV")
        if db_col not in info:
            errs.append(f"{label}: database column {table}.{db_col} does not exist")
    if len(set(columns.values())) != len(columns):
        errs.append(f"{label}: two CSV columns map to the same database column")
    key_csv = spec.get("key_csv")
    if key_csv not in columns:
        errs.append(f"{label}: key_csv {key_csv!r} must appear in 'columns'")
    for db_col in spec["constants"]:
        if db_col not in info:
            errs.append(f"{label}: constants column {table}.{db_col} does not exist")
        if db_col in columns.values():
            errs.append(f"{label}: constants column {db_col} is also mapped from the CSV")

    link_col = None
    if label == "students":
        link = spec.get("institution_link") or {}
        link_col = link.get("db_column")
        if link_col not in info:
            errs.append(f"students: institution_link.db_column {link_col!r} does not exist in {table}")
        if link.get("mode") not in ("natural", "lookup"):
            errs.append("students: institution_link.mode must be 'natural' or 'lookup'")
        if link_col in columns.values():
            errs.append("students: institution_link.db_column must not also appear in 'columns'")
        if link.get("mode") == "lookup":
            ispec = conn_spec_cache.get("institutions")
            if ispec is not None and ispec.get("table") in tables:
                iinfo = table_info(conn, ispec["table"])
                if link.get("lookup_column") not in iinfo:
                    errs.append(f"students: lookup_column {link.get('lookup_column')!r} not in {ispec['table']}")

    provided = set(columns.values()) | set(spec["constants"]) | ({link_col} if link_col else set())
    for name, c in info.items():
        auto_pk = c["pk"] and (c["type"] or "").upper() == "INTEGER"
        if c["notnull"] and c["default"] is None and not auto_pk and name not in provided:
            errs.append(f"{label}: {table}.{name} is NOT NULL with no default but is not provided by the mapping "
                        "(add it to 'columns' or 'constants', or the schema is incompatible)")
    return errs


conn_spec_cache: dict = {}


# --------------------------------------------------------------------------- #
# Planning and execution
# --------------------------------------------------------------------------- #
def load_existing(conn, spec: dict, extra_cols: list[str] | None = None) -> dict:
    cols = list(spec["columns"].values()) + (extra_cols or [])
    key_db = spec["columns"][spec["key_csv"]]
    sql = f"SELECT {qi(key_db)}, " + ", ".join(qi(c) for c in cols) + f" FROM {qi(spec['table'])}"
    out = {}
    for row in conn.execute(sql):
        out[norm(row[0])] = {c: norm(v) for c, v in zip(cols, row[1:])}
    return out


def diff_columns(row: dict, spec: dict, existing_row: dict) -> list[str]:
    return [db for csv_col, db in spec["columns"].items() if norm(row[csv_col]) != existing_row.get(db, "")]


def insert_row(conn, spec: dict, row: dict, extra: dict | None = None):
    cols = list(spec["columns"].values())
    vals = [row[c] for c in spec["columns"]]
    for k, v in spec["constants"].items():
        cols.append(k)
        vals.append(v)
    for k, v in (extra or {}).items():
        cols.append(k)
        vals.append(v)
    sql = f"INSERT INTO {qi(spec['table'])} ({', '.join(qi(c) for c in cols)}) VALUES ({', '.join('?' * len(cols))})"
    conn.execute(sql, vals)


def execute(conn, mapping, inst_rows, stu_rows, apply: bool, skip_conflicts: bool):
    ispec, sspec = mapping["institutions"], mapping["students"]
    link = sspec["institution_link"]
    i_key_csv, s_key_csv = ispec["key_csv"], sspec["key_csv"]
    i_key_db = ispec["columns"][i_key_csv]

    result = {
        "institutions": {"inserted": 0, "skipped": 0, "conflicts": []},
        "students": {"inserted": 0, "skipped": 0, "conflicts": []},
        "pending_inserts": {"institutions": 0, "students": 0},
    }

    # ---------------- institutions
    existing_i = load_existing(conn, ispec)
    seen = set()
    to_insert_i = []
    conflict_inst_keys = set()
    for r in inst_rows:
        key = norm(r[i_key_csv])
        if key in seen:
            result["institutions"]["conflicts"].append((key, "duplicate key inside the CSV"))
            conflict_inst_keys.add(key)
            continue
        seen.add(key)
        if key in existing_i:
            d = diff_columns(r, ispec, existing_i[key])
            if d:
                result["institutions"]["conflicts"].append((key, "already exists with different values in: " + ", ".join(d)))
                conflict_inst_keys.add(key)
            else:
                result["institutions"]["skipped"] += 1
        else:
            to_insert_i.append(r)
    result["pending_inserts"]["institutions"] = len(to_insert_i)

    inserted_inst_keys = set()
    if apply:
        for r in to_insert_i:
            key = norm(r[i_key_csv])
            try:
                insert_row(conn, ispec, r)
                result["institutions"]["inserted"] += 1
                inserted_inst_keys.add(key)
            except sqlite3.IntegrityError as exc:
                result["institutions"]["conflicts"].append((key, f"database constraint: {exc}"))
                conflict_inst_keys.add(key)
    else:
        inserted_inst_keys = {norm(r[i_key_csv]) for r in to_insert_i}

    known_inst = (set(existing_i) | inserted_inst_keys) - conflict_inst_keys

    # lookup values for the institution link
    lookup_vals: dict[str, str] = {}
    if link["mode"] == "lookup":
        lc = link["lookup_column"]
        for k, v in conn.execute(f"SELECT {qi(i_key_db)}, {qi(lc)} FROM {qi(ispec['table'])}"):
            lookup_vals[norm(k)] = v

    # ---------------- students
    s_cols = list(sspec["columns"].values())
    link_col = link["db_column"]
    existing_s = load_existing(conn, sspec, [link_col])
    seen = set()
    for r in stu_rows:
        key = norm(r[s_key_csv])
        inst_key = norm(r["institution_id"])
        if key in seen:
            result["students"]["conflicts"].append((key, "duplicate key inside the CSV"))
            continue
        seen.add(key)
        if inst_key not in known_inst:
            reason = ("parent institution is in conflict" if inst_key in conflict_inst_keys
                      else f"institution {inst_key} not found in database or import set")
            result["students"]["conflicts"].append((key, reason))
            continue
        if key in existing_s:
            d = diff_columns(r, sspec, existing_s[key])
            if link["mode"] == "natural" and existing_s[key].get(link_col, "") != inst_key:
                d.append(link_col)
            if d:
                result["students"]["conflicts"].append((key, "already exists with different values in: " + ", ".join(d)))
            else:
                result["students"]["skipped"] += 1
            continue
        # new student
        if link["mode"] == "natural":
            link_value = inst_key
        else:
            if apply:
                if inst_key not in lookup_vals or lookup_vals[inst_key] is None:
                    row = conn.execute(
                        f"SELECT {qi(link['lookup_column'])} FROM {qi(ispec['table'])} WHERE {qi(i_key_db)} = ?",
                        (inst_key,)).fetchone()
                    lookup_vals[inst_key] = row[0] if row else None
                link_value = lookup_vals.get(inst_key)
                if link_value is None:
                    result["students"]["conflicts"].append((key, f"cannot resolve lookup value for {inst_key}"))
                    continue
            else:
                link_value = None  # resolvable once the institution row exists
        if apply:
            try:
                insert_row(conn, sspec, r, {link_col: link_value})
                result["students"]["inserted"] += 1
            except sqlite3.IntegrityError as exc:
                result["students"]["conflicts"].append((key, f"database constraint: {exc}"))
        else:
            result["pending_inserts"]["students"] += 1
    return result


def print_report(result: dict, apply: bool, show: int) -> int:
    print("\n" + "=" * 66)
    print("IMPORT REPORT -- " + ("APPLY MODE" if apply else "DRY RUN (nothing was written)"))
    print("=" * 66)
    total_conflicts = 0
    for label in ("institutions", "students"):
        r = result[label]
        n = len(r["conflicts"])
        total_conflicts += n
        ins = r["inserted"] if apply else result["pending_inserts"][label]
        print(f"{label:<13}: {'inserted' if apply else 'would insert'} {ins:>5} | skipped (already present) {r['skipped']:>5} | conflicts {n:>5}")
        for key, reason in r["conflicts"][:show]:
            print(f"    conflict {key}: {reason}")
        if n > show:
            print(f"    ... {n - show} more conflict(s) not shown (use --show N)")
    return total_conflicts


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Safely import the fictional APAAR-Connect dataset into an EXISTING SQLite database.")
    ap.add_argument("--db", help="path to your existing SQLite database (or set env APAAR_DB_PATH)")
    ap.add_argument("--data-dir", default=str(HERE), help="folder containing institutions.csv and students.csv")
    ap.add_argument("--mapping", help="JSON mapping file (see --write-mapping-template)")
    ap.add_argument("--inspect", action="store_true", help="print the database schema (read-only) and exit")
    ap.add_argument("--write-mapping-template", metavar="PATH", help="write an editable mapping template and exit (never overwrites)")
    ap.add_argument("--apply", action="store_true", help="really insert rows (default is dry-run)")
    ap.add_argument("--skip-conflicts", action="store_true", help="with --apply: insert non-conflicting rows even if conflicts exist")
    ap.add_argument("--no-backup", action="store_true", help="with --apply: do not make a backup copy first (not recommended)")
    ap.add_argument("--show", type=int, default=10, help="how many conflicts to print per table (default 10)")
    args = ap.parse_args()

    if args.write_mapping_template:
        p = Path(args.write_mapping_template)
        if p.exists():
            die(f"{p} already exists; refusing to overwrite")
        p.write_text(json.dumps(template_mapping(), indent=2) + "\n", encoding="utf-8")
        print(f"Wrote mapping template: {p}\nEdit it to match your schema, then run a dry run.")
        return 0

    db_path = args.db or os.environ.get("APAAR_DB_PATH")
    if not db_path:
        die("no database specified. Pass --db PATH or set the APAAR_DB_PATH environment variable to the SQLite file your Flask app uses.")

    if args.inspect:
        conn = connect(db_path, writable=False)
        cmd_inspect(conn)
        conn.close()
        return 0

    if not args.mapping:
        die("--mapping is required (use --inspect, then --write-mapping-template to create one).")

    # 1. dataset must be internally valid before anything touches the database
    try:
        import generate_dataset as gd
    except ImportError:
        die("generate_dataset.py must sit next to import_dataset.py")
    data_dir = Path(args.data_dir).resolve()
    ok, _ = gd.validate(data_dir, quiet=True)
    if not ok:
        die(f"dataset in {data_dir} failed validation; run: python generate_dataset.py --validate-only --out \"{data_dir}\"")
    inst_headers, inst_rows = read_csv(data_dir / INST_CSV)
    stu_headers, stu_rows = read_csv(data_dir / STUDENT_CSV)

    # 2. mapping + schema checks (read-only connection)
    mapping = load_mapping(args.mapping)
    ro = connect(db_path, writable=False)
    tables = list_tables(ro)
    conn_spec_cache["institutions"] = mapping["institutions"]
    errs = check_section(ro, "institutions", mapping["institutions"], inst_headers, tables)
    errs += check_section(ro, "students", mapping["students"], stu_headers, tables)
    if "institution_id" not in stu_headers:
        errs.append("students.csv has no institution_id column")
    if errs:
        print("SCHEMA / MAPPING INCOMPATIBLE -- nothing was changed:", file=sys.stderr)
        for e in errs:
            print("  - " + e, file=sys.stderr)
        print("Run --inspect to see your real schema and adjust the mapping file.", file=sys.stderr)
        return 1
    print(f"Schema check passed for {Path(db_path).name}. Dataset validated: {len(inst_rows)} institutions, {len(stu_rows)} students.")

    # 3. dry run
    if not args.apply:
        result = execute(ro, mapping, inst_rows, stu_rows, apply=False, skip_conflicts=False)
        ro.close()
        conflicts = print_report(result, apply=False, show=args.show)
        print("\nDry run complete. Re-run with --apply to import." + (" Conflicts exist; see above." if conflicts else ""))
        return 0

    # 4. apply
    if not args.no_backup:
        backup = Path(f"{Path(db_path).expanduser().resolve()}.backup-{datetime.now():%Y%m%d-%H%M%S}")
        if backup.exists():
            die(f"backup path already exists: {backup}")
        dst = sqlite3.connect(str(backup))
        ro.backup(dst)
        dst.close()
        print(f"Backup written: {backup}")
    ro.close()

    conn = connect(db_path, writable=True)
    conn.isolation_level = None  # explicit transaction control
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("BEGIN IMMEDIATE")
        fk_before = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        result = execute(conn, mapping, inst_rows, stu_rows, apply=True, skip_conflicts=args.skip_conflicts)
        conflicts = print_report(result, apply=True, show=args.show)
        if conflicts and not args.skip_conflicts:
            conn.execute("ROLLBACK")
            print("\nConflicts found: transaction ROLLED BACK, database unchanged. "
                  "Review the conflicts, or re-run with --skip-conflicts to import only the non-conflicting rows.")
            return 2
        fk_after = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        if fk_after > fk_before:
            conn.execute("ROLLBACK")
            die("foreign-key check failed after inserts; transaction rolled back, database unchanged.")
        conn.execute("COMMIT")
        print("\nCommitted. Existing rows were not modified or deleted.")
        return 0
    except Exception as exc:  # noqa: BLE001 - always roll back on any failure
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        die(f"import failed and was rolled back: {exc}")
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
