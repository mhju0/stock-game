"""Additive migration for the historical market data tables.

Creates the five tables app/history_models.py declares on its own metadata:
instruments, instrument_tickers, price_bars, fx_rates and split_events, with
their checks and as-of indexes. Existing application tables and rows are never
read or changed, and app startup does not create these tables.

On PostgreSQL it also enables row level security on the five tables and
revokes every privilege PUBLIC and the Supabase `anon` and `authenticated`
roles hold on them and their id sequences. Nothing else is touched.

- It does not run automatically from the app.
- It defaults to check-only mode; nothing is written without --apply.
- It is safe to rerun: tables already in place are skipped.
- A history table that exists but differs from the models (columns, types,
  nullability, indexes, checks or foreign keys) stops the run before anything
  is written. Fix such drift by hand; the script never alters a table.

The application works with or without these tables, so there is no deployment
order. Production usage is manual and must follow a database backup.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Numeric, String, Table, create_engine, inspect, text
from sqlalchemy.engine import Connection, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = f"sqlite:///{BACKEND_DIR}/stock_game.db"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.history_models import HISTORY_TABLES, history_metadata  # noqa: E402

API_ROLES = ("anon", "authenticated")


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _quoted(conn: Connection, name: str) -> str:
    return conn.dialect.identifier_preparer.quote(name)


def _type_shape(column_type, dialect: str) -> tuple:
    try:
        python_type = column_type.python_type
    except NotImplementedError:
        python_type = None
    if isinstance(column_type, Numeric):
        return (python_type, column_type.precision, column_type.scale)
    if isinstance(column_type, String):
        return (python_type, column_type.length)
    if isinstance(column_type, DateTime) and dialect == "postgresql":
        return (python_type, column_type.timezone)
    if isinstance(column_type, BigInteger):
        return (python_type, BigInteger)
    return (python_type,)


def table_drift(conn: Connection, table: Table) -> list[str]:
    """Differences between an existing table and its model; empty when they match."""
    inspector = inspect(conn)
    name = table.name
    problems: list[str] = []

    actual_columns = {column["name"]: column for column in inspector.get_columns(name)}
    expected_names = {column.name for column in table.columns}
    if set(actual_columns) != expected_names:
        missing = sorted(expected_names - set(actual_columns))
        extra = sorted(set(actual_columns) - expected_names)
        problems.append(f"{name} columns differ (missing {missing}, unexpected {extra})")
    for column in table.columns:
        actual = actual_columns.get(column.name)
        if actual is None:
            continue
        if bool(actual["nullable"]) != bool(column.nullable):
            problems.append(f"{name}.{column.name} nullable is {actual['nullable']}, expected {column.nullable}")
        if _type_shape(actual["type"], conn.dialect.name) != _type_shape(column.type, conn.dialect.name):
            problems.append(f"{name}.{column.name} type is {actual['type']}, expected {column.type}")

    expected_pk = [column.name for column in table.primary_key.columns]
    if inspector.get_pk_constraint(name)["constrained_columns"] != expected_pk:
        problems.append(f"{name} primary key differs from {expected_pk}")

    actual_indexes = {
        index["name"]: (list(index["column_names"]), bool(index["unique"]))
        for index in inspector.get_indexes(name)
    }
    for index in table.indexes:
        expected = ([column.name for column in index.columns], bool(index.unique))
        if actual_indexes.get(index.name) != expected:
            problems.append(f"{name} index {index.name} is {actual_indexes.get(index.name)}, expected {expected}")

    actual_checks = {check["name"] for check in inspector.get_check_constraints(name)}
    for check in table.constraints:
        if isinstance(check, CheckConstraint) and check.name not in actual_checks:
            problems.append(f"{name} check {check.name} is missing")

    actual_fks = {
        (tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"]))
        for fk in inspector.get_foreign_keys(name)
    }
    for fk in table.foreign_key_constraints:
        expected_fk = (
            tuple(column.name for column in fk.columns),
            fk.referred_table.name,
            tuple(element.column.name for element in fk.elements),
        )
        if expected_fk not in actual_fks:
            problems.append(f"{name} foreign key {expected_fk} is missing")
    return problems


def _grantees(conn: Connection, relation: str, roles: tuple[str, ...]) -> list[str]:
    """PUBLIC and the given roles, where they hold a direct grant on the relation."""
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT acl.grantee = 0 AS is_public, grantee.rolname
            FROM pg_class c
            CROSS JOIN LATERAL aclexplode(c.relacl) acl
            LEFT JOIN pg_roles grantee ON grantee.oid = acl.grantee
            WHERE c.oid = CAST(:relation AS regclass)
            """
        ),
        {"relation": relation},
    ).all()
    held = []
    if any(is_public for is_public, _ in rows):
        held.append("PUBLIC")
    held += [_quoted(conn, role) for role in roles if any(name == role for _, name in rows)]
    return held


def hardening_statements(
    conn: Connection, roles: tuple[str, ...] = API_ROLES, *, tables: tuple[str, ...] = HISTORY_TABLES,
) -> list[str]:
    """RLS and REVOKE statements still needed on the existing history tables."""
    schema = _quoted(conn, conn.execute(text("SELECT current_schema()")).scalar_one())
    inspector = inspect(conn)
    statements: list[str] = []
    for table in tables:
        if not inspector.has_table(table):
            continue
        qualified = f"{schema}.{_quoted(conn, table)}"
        if not conn.execute(
            text("SELECT relrowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"), {"t": qualified}
        ).scalar_one():
            statements.append(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        grantees = _grantees(conn, qualified, roles)
        if grantees:
            statements.append(f"REVOKE ALL ON TABLE {qualified} FROM {', '.join(grantees)}")
        sequence = conn.execute(
            text("SELECT pg_get_serial_sequence(:t, 'id')"), {"t": qualified}
        ).scalar_one()
        if sequence:
            grantees = _grantees(conn, sequence, roles)
            if grantees:
                statements.append(f"REVOKE ALL ON SEQUENCE {sequence} FROM {', '.join(grantees)}")
    return statements


def _all_drift(conn: Connection) -> list[str]:
    inspector = inspect(conn)
    problems: list[str] = []
    for table in history_metadata.sorted_tables:
        if inspector.has_table(table.name):
            problems += table_drift(conn, table)
    return problems


def migrate(conn: Connection, apply: bool, roles: tuple[str, ...] = API_ROLES) -> None:
    """Report the history tables' state and, with apply, create and harden them."""
    if apply and conn.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    drift = _all_drift(conn)
    if drift:
        raise SystemExit("history tables differ from the models; nothing was written:\n" + "\n".join(drift))

    inspector = inspect(conn)
    missing = [table for table in history_metadata.sorted_tables if not inspector.has_table(table.name)]
    for table in history_metadata.sorted_tables:
        if table not in missing:
            print(f"[skip] table {table.name} already exists")
    if missing and apply:
        history_metadata.create_all(conn, tables=missing, checkfirst=False)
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
        if leftover or any(not inspect(conn).has_table(name) for name in HISTORY_TABLES):
            raise SystemExit("history tables are incomplete after apply; nothing was committed")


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
    if not args.apply and sqlite_file not in (None, "", ":memory:") and not Path(sqlite_file).exists():
        print("[missing] SQLite database and history tables. --apply would create them")
        print("[done] check-only. No changes were written")
        return 0
    engine = create_engine(database_url)

    print(f"History storage migration ({engine.dialect.name})")
    with engine.begin() as conn:
        migrate(conn, apply=args.apply)
    print("[done] applied" if args.apply else "[done] check-only; no changes were written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
