"""Additive migration for historical ingestion bookkeeping and playable windows.

Creates the six tables app/history_ingestion_models.py declares on its own
metadata: instrument_identifiers, source_manifests, ingest_batches,
trading_days, trading_suspensions and playable_windows. It needs the 005
history tables (instruments is a foreign-key target) and stops if they are
missing. It never reads or changes the application tables or the 005 tables.

On PostgreSQL it also enables row level security on the six tables and revokes
every privilege PUBLIC and the Supabase `anon` and `authenticated` roles hold
on them and their id sequences, the same as 005.

- It does not run automatically from the app.
- It defaults to check-only mode; nothing is written without --apply.
- It is safe to rerun: tables already in place are skipped.
- A table that exists but differs from the models stops the run before
  anything is written. Fix such drift by hand; the script never alters a table.

Production usage is manual, follows a database backup and needs its own approval.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = f"sqlite:///{BACKEND_DIR}/stock_game.db"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.history_ingestion_models import INGESTION_TABLES, ingestion_metadata  # noqa: E402
from app.history_models import HISTORY_TABLES  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "history_storage_migration", Path(__file__).with_name("005_history_storage.py")
)
storage_migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(storage_migration)

API_ROLES = storage_migration.API_ROLES
normalize_database_url = storage_migration.normalize_database_url
table_drift = storage_migration.table_drift


def hardening_statements(conn: Connection, roles: tuple[str, ...] = API_ROLES) -> list[str]:
    """RLS and REVOKE statements still needed on the existing ingestion tables."""
    quoted = storage_migration._quoted
    schema = quoted(conn, conn.execute(text("SELECT current_schema()")).scalar_one())
    inspector = inspect(conn)
    statements: list[str] = []
    for table in INGESTION_TABLES:
        if not inspector.has_table(table):
            continue
        qualified = f"{schema}.{quoted(conn, table)}"
        if not conn.execute(
            text("SELECT relrowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"), {"t": qualified}
        ).scalar_one():
            statements.append(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        grantees = storage_migration._grantees(conn, qualified, roles)
        if grantees:
            statements.append(f"REVOKE ALL ON TABLE {qualified} FROM {', '.join(grantees)}")
        sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {"t": qualified}).scalar_one()
        if sequence:
            grantees = storage_migration._grantees(conn, sequence, roles)
            if grantees:
                statements.append(f"REVOKE ALL ON SEQUENCE {sequence} FROM {', '.join(grantees)}")
    return statements


def _all_drift(conn: Connection) -> list[str]:
    inspector = inspect(conn)
    problems: list[str] = []
    for table in ingestion_metadata.sorted_tables:
        if inspector.has_table(table.name):
            problems += table_drift(conn, table)
    return problems


def migrate(conn: Connection, apply: bool, roles: tuple[str, ...] = API_ROLES) -> None:
    """Report the ingestion tables' state and, with apply, create and harden them."""
    if apply and conn.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    inspector = inspect(conn)
    absent_storage = [name for name in HISTORY_TABLES if not inspector.has_table(name)]
    if absent_storage:
        raise SystemExit(
            "the 005 history tables are missing (" + ", ".join(absent_storage)
            + "); run 005_history_storage.py first. Nothing was written"
        )
    drift = _all_drift(conn)
    if drift:
        raise SystemExit("ingestion tables differ from the models; nothing was written:\n" + "\n".join(drift))

    missing = [table for table in ingestion_metadata.sorted_tables if not inspector.has_table(table.name)]
    for table in ingestion_metadata.sorted_tables:
        if table not in missing:
            print(f"[skip] table {table.name} already exists")
    if missing and apply:
        ingestion_metadata.create_all(conn, tables=missing, checkfirst=False)
        for table in missing:
            print(f"[applied] CREATE TABLE {table.name}")
    else:
        for table in missing:
            print(f"[missing] table {table.name}; --apply would create it")

    if conn.dialect.name != "postgresql":
        print(f"[skip] {conn.dialect.name} has no row level security or roles to revoke")
    else:
        if missing and not apply:
            print("[missing] --apply would also enable row level security and revoke grants on new tables")
        statements = hardening_statements(conn, roles)
        if not statements:
            print("[skip] row level security is on and no grants to revoke")
        for sql in statements:
            if apply:
                conn.execute(text(sql))
                print(f"[applied] {sql}")
            else:
                print(f"[pending] --apply would run: {sql}")

    if apply:
        leftover = _all_drift(conn)
        if conn.dialect.name == "postgresql":
            leftover += hardening_statements(conn, roles)
        if leftover or any(not inspect(conn).has_table(name) for name in INGESTION_TABLES):
            raise SystemExit("ingestion tables are incomplete after apply; nothing was committed")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", help="Defaults to DATABASE_URL, then the local SQLite file.")
    parser.add_argument("--apply", action="store_true", help="Create and harden the missing tables.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    database_url = make_url(normalize_database_url(
        args.database_url or os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL
    ))
    sqlite_file = database_url.database if database_url.get_backend_name() == "sqlite" else None
    if sqlite_file not in (None, "", ":memory:") and not Path(sqlite_file).exists():
        print("[missing] SQLite database; run 005_history_storage.py --apply first")
        print("[done] nothing was written")
        return 0 if not args.apply else 1
    engine = create_engine(database_url)

    print(f"History ingestion migration ({engine.dialect.name})")
    with engine.begin() as conn:
        migrate(conn, apply=args.apply)
    print("[done] applied" if args.apply else "[done] check-only; no changes were written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
