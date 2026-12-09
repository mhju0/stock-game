"""Create and harden the isolated historical session and guest tables."""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Connection, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.historical_session_models import historical_session_metadata  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "history_storage_migration", Path(__file__).with_name("005_history_storage.py")
)
storage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(storage)


def session_table_drift(conn: Connection, table) -> list[str]:
    drift = storage.table_drift(conn, table)
    inspector = inspect(conn)
    for key in inspector.get_foreign_keys(table.name):
        if (key["referred_table"] in {"users", "historical_guests"}
                and key["options"].get("ondelete") != "CASCADE"):
            drift.append(f"{table.name} owner deletion does not cascade")
    if table.name == "historical_game_sessions":
        checks = {check["name"]: check for check in inspector.get_check_constraints(table.name)}
        ownership = checks.get("ck_historical_game_sessions_one_owner", {})
        expression = re.sub(r"\s+", "", ownership.get("sqltext", "")).lower()
        if (not re.fullmatch(r"\(*\(user_idisnull\)<>\(guest_idisnull\)\)*", expression)
                or ownership.get("dialect_options", {}).get("not_valid")):
            drift.append(f"{table.name} requires an exclusive account or guest owner")
    return drift


def migrate(conn: Connection, apply: bool, roles: tuple[str, ...] = storage.API_ROLES) -> None:
    inspector = inspect(conn)
    prerequisites = ("users", "playable_windows")
    missing = [name for name in prerequisites if not inspector.has_table(name)]
    if missing:
        raise SystemExit(f"missing prerequisites: {', '.join(missing)}; nothing was written")
    tables = historical_session_metadata.sorted_tables
    present = [table for table in tables if inspector.has_table(table.name)]
    drift = [problem for table in present for problem in session_table_drift(conn, table)]
    if drift:
        raise SystemExit("historical session schema drift; nothing was written:\n" + "\n".join(drift))

    if apply and conn.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    missing_tables = [table for table in tables if table not in present]
    if apply:
        historical_session_metadata.create_all(conn, tables=missing_tables, checkfirst=False)
    for table in missing_tables:
        print(f"[applied] CREATE TABLE {table.name}" if apply else f"[missing] table {table.name}")
    for table in present:
        print(f"[skip] table {table.name} already exists")

    if conn.dialect.name == "postgresql":
        names = tuple(table.name for table in tables)
        for statement in storage.hardening_statements(conn, roles, tables=names):
            if apply:
                conn.exec_driver_sql(statement)
            print(f"[{'applied' if apply else 'pending'}] {statement}")
        if apply and storage.hardening_statements(conn, roles, tables=names):
            raise SystemExit("historical session access hardening incomplete; nothing was committed")

    if apply:
        drift = [problem for table in tables for problem in session_table_drift(conn, table)]
        if drift:
            raise SystemExit("historical session schema drift; nothing was committed:\n" + "\n".join(drift))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", help="Defaults to DATABASE_URL, then the local SQLite file.")
    parser.add_argument("--apply", action="store_true", help="Create and harden the missing tables.")
    args = parser.parse_args()
    url = make_url(storage.normalize_database_url(
        args.database_url or os.environ.get("DATABASE_URL") or f"sqlite:///{BACKEND_DIR}/stock_game.db"
    ))
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        if not Path(url.database).exists():
            raise SystemExit("SQLite database is missing; nothing was written")
    engine = create_engine(url)
    with engine.begin() as conn:
        migrate(conn, apply=args.apply)
    print("[done] applied" if args.apply else "[done] check-only; no changes were written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
