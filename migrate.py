"""Apply versioned, additive SQLite migrations to the configured project database."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing

from database import DEFAULT_DATABASE_PATH


PROJECT_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = PROJECT_DIR / "migrations"
BASE_TABLES = frozenset({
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
})


class MigrationError(RuntimeError):
    """Raised when a migration target is unsafe or a migration cannot complete."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    path: Path


@dataclass(frozen=True)
class MigrationResult:
    applied_versions: tuple[str, ...]
    backup_path: Path | None


def configured_database_path() -> Path:
    """Return the same database path selected by the Flask application."""
    import os

    return Path(os.environ.get("APAAR_CONNECT_DATABASE", DEFAULT_DATABASE_PATH))


def _resolve_existing_path(path: str | Path, label: str) -> Path:
    try:
        resolved = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise MigrationError(f"{label} does not resolve to an existing path: {path}") from error
    if not resolved.is_file():
        raise MigrationError(f"{label} is not a regular file: {resolved}")
    return resolved


def _connect_existing_database(path: Path) -> sqlite3.Connection:
    uri = f"{path.as_uri()}?mode=rw"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return connection
    except sqlite3.Error as error:
        raise MigrationError(f"Cannot open the existing SQLite database: {error}") from error


def _load_migrations(directory: Path) -> tuple[Migration, ...]:
    if not directory.is_dir():
        raise MigrationError(f"Migration directory not found: {directory}")
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        version, separator, name = path.stem.partition("_")
        if not separator or not version.isdigit() or not name:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        migrations.append(Migration(version, name, path))
    versions = [migration.version for migration in migrations]
    if len(versions) != len(set(versions)):
        raise MigrationError("Migration versions must be unique.")
    if versions != sorted(versions):
        raise MigrationError("Migration files must be ordered by version.")
    return tuple(migrations)


def _database_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _check_project_schema(connection: sqlite3.Connection, path: Path) -> None:
    missing = BASE_TABLES - _database_tables(connection)
    if missing:
        names = ", ".join(sorted(missing))
        raise MigrationError(
            f"Refusing unexpected database at {path}; required project tables are missing: {names}"
        )


def _applied_versions(connection: sqlite3.Connection) -> set[str]:
    if "schema_migrations" not in _database_tables(connection):
        return set()
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(schema_migrations)")
    }
    if not {"version", "name", "applied_at"}.issubset(columns):
        raise MigrationError("Existing schema_migrations table has an unexpected layout.")
    return {
        row[0]
        for row in connection.execute("SELECT version FROM schema_migrations")
    }


def _create_backup(database_path: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = database_path.with_name(f"{database_path.name}.backup-{timestamp}")
    try:
        with closing(sqlite3.connect(
            f"file:{database_path.as_posix()}?mode=ro", uri=True
        )) as source:
            with closing(sqlite3.connect(str(backup_path))) as backup:
                source.backup(backup)
    except sqlite3.Error as error:
        backup_path.unlink(missing_ok=True)
        raise MigrationError(f"Could not back up database before migration: {error}") from error
    return backup_path


def _execute_sql_file(connection: sqlite3.Connection, migration: Migration) -> None:
    try:
        contents = migration.path.read_text(encoding="utf-8")
    except OSError as error:
        raise MigrationError(f"Could not read migration {migration.path.name}: {error}") from error
    for statement in contents.split(";"):
        if statement.strip():
            connection.execute(statement)


def apply_migrations(
    database_path: str | Path,
    *,
    expected_database_path: str | Path,
    migrations_directory: str | Path = MIGRATIONS_DIR,
) -> MigrationResult:
    """Apply pending migrations only to the explicitly expected existing database."""
    target = _resolve_existing_path(database_path, "Migration target")
    expected = _resolve_existing_path(expected_database_path, "Configured database")
    if target != expected:
        raise MigrationError(
            f"Refusing unexpected migration target {target}; configured database is {expected}."
        )

    migrations = _load_migrations(Path(migrations_directory).resolve())
    connection = _connect_existing_database(target)
    try:
        _check_project_schema(connection, target)
        applied = _applied_versions(connection)
        known = {migration.version for migration in migrations}
        unknown = applied - known
        if unknown:
            raise MigrationError(
                "Database contains migration versions absent from this project: "
                + ", ".join(sorted(unknown))
            )
        pending = tuple(migration for migration in migrations if migration.version not in applied)
        if not pending:
            return MigrationResult((), None)

        backup_path = _create_backup(target)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            existing_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if existing_violations:
                raise MigrationError(
                    f"Existing database has {len(existing_violations)} foreign-key violation(s)."
                )
            for migration in pending:
                _execute_sql_file(connection, migration)
                connection.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                    (migration.version, migration.name),
                )
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise MigrationError(
                    f"Migration would create {len(violations)} foreign-key violation(s)."
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        return MigrationResult(tuple(migration.version for migration in pending), backup_path)
    finally:
        connection.close()


def main() -> int:
    configured = configured_database_path()
    parser = argparse.ArgumentParser(
        description="Apply additive APAAR-Connect SQLite migrations to the configured database."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=configured,
        help="existing database path; must match APAAR_CONNECT_DATABASE or the project default",
    )
    args = parser.parse_args()
    try:
        result = apply_migrations(args.database, expected_database_path=configured)
    except MigrationError as error:
        parser.exit(1, f"Migration refused: {error}\n")
    if not result.applied_versions:
        print("Database is already up to date; no backup or changes were made.")
        return 0
    print(f"Applied migration versions: {', '.join(result.applied_versions)}")
    print(f"Pre-migration backup: {result.backup_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())