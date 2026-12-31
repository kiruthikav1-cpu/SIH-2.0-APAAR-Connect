"""Interactively provision an admin account without a default password."""

from __future__ import annotations

import argparse
import getpass
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from auth import AuthSchemaError, auth_schema_installed, provision_user
from database import DEFAULT_DATABASE_PATH, connect_database


def configured_database_path() -> Path:
    return Path(os.environ.get("APAAR_CONNECT_DATABASE", DEFAULT_DATABASE_PATH))


def validate_database_path(database_path: str | Path, configured_path: str | Path) -> Path:
    try:
        target = Path(database_path).expanduser().resolve(strict=True)
        configured = Path(configured_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ValueError("The configured database and target must both exist.") from error
    if not target.is_file() or not configured.is_file():
        raise ValueError("The configured database and target must be existing files.")
    if target != configured:
        raise ValueError(
            f"Refusing database outside the configured project database path: {configured}"
        )
    return target


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create an admin account in an already migrated APAAR-Connect database."
    )
    configured = configured_database_path()
    parser.add_argument("--database", type=Path, default=configured)
    parser.add_argument(
        "--role", required=True, choices=("GOVERNMENT_ADMIN", "COLLEGE_ADMIN")
    )
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--institution-id")
    args = parser.parse_args()

    try:
        database_path = validate_database_path(args.database, configured)
    except ValueError as error:
        parser.exit(1, f"Account provisioning refused: {error}\n")
    if args.role == "COLLEGE_ADMIN" and not args.institution_id:
        parser.error("--institution-id is required for COLLEGE_ADMIN")
    if args.role == "GOVERNMENT_ADMIN" and args.institution_id:
        parser.error("--institution-id is not allowed for GOVERNMENT_ADMIN")

    password = getpass.getpass("Choose a password (minimum 12 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        parser.exit(1, "Passwords did not match; no account was created.\n")

    try:
        with closing(connect_database(database_path)) as connection:
            if not auth_schema_installed(connection):
                parser.exit(1, "Authentication schema is not installed; no account was created.\n")
            with connection:
                user_id = provision_user(
                    connection,
                    username=args.username,
                    email=args.email,
                    display_name=args.display_name,
                    role=args.role,
                    password=password,
                    institution_id=args.institution_id,
                )
    except (AuthSchemaError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Account provisioning failed: {error}\n")
    print(f"Provisioned {args.role} account {args.username!r} ({user_id}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())