"""History storage tables (app/history_models.py) and 005_history_storage.py."""

import importlib.util
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.database import Base
import app.models  # noqa: F401  (registers the app tables on Base)
from app.history_models import (
    HISTORY_TABLES,
    fx_rates,
    history_metadata,
    instrument_tickers,
    instruments,
    price_bars,
    split_events,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrations" / "005_history_storage.py"
spec = importlib.util.spec_from_file_location("history_storage_migration", SCRIPT)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

EXPECTED_TABLES = {"instruments", "instrument_tickers", "price_bars", "fx_rates", "split_events"}
T0 = datetime(2026, 1, 5, 22, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 1, 6, 22, 0, tzinfo=timezone.utc)


def _tables(engine):
    return set(inspect(engine).get_table_names())


def _seed_app_data(engine):
    """An existing Stock Game database: app tables with a user in them."""
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (username, hashed_password) VALUES ('existing', 'x')"))


@pytest.fixture
def sqlite_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'history.db'}")
    yield engine
    engine.dispose()


@pytest.fixture
def migrated_sqlite(sqlite_engine):
    with sqlite_engine.begin() as conn:
        migration.migrate(conn, apply=True)
    return sqlite_engine


# --- metadata -----------------------------------------------------------------


def test_history_tables_live_outside_the_app_metadata():
    assert set(HISTORY_TABLES) == EXPECTED_TABLES
    assert set(history_metadata.tables) == EXPECTED_TABLES
    assert not EXPECTED_TABLES & set(Base.metadata.tables)


def test_app_create_all_leaves_history_tables_alone(sqlite_engine):
    Base.metadata.create_all(sqlite_engine)

    assert not EXPECTED_TABLES & _tables(sqlite_engine)


def test_every_data_table_records_provenance_and_has_an_as_of_index():
    for table in (instrument_tickers, price_bars, fx_rates, split_events):
        for column in ("provider", "revision", "available_at", "ingested_at"):
            assert not table.c[column].nullable, f"{table.name}.{column}"
        as_of = [index for index in table.indexes if index.name.endswith("_as_of")]
        assert len(as_of) == 1 and list(as_of[0].columns)[-1].name == "available_at"
        assert any(
            index.unique and {"provider", "revision"} <= {c.name for c in index.columns}
            for index in table.indexes
        )


def test_prices_and_rates_are_exact_numerics():
    for column in (price_bars.c.open, price_bars.c.high, price_bars.c.low, price_bars.c.close, fx_rates.c.rate):
        assert column.type.precision and column.type.scale and column.type.asdecimal


# --- SQLite migration ---------------------------------------------------------


def test_check_only_writes_nothing_on_a_fresh_database(sqlite_engine, capsys):
    with sqlite_engine.begin() as conn:
        migration.migrate(conn, apply=False)

    assert _tables(sqlite_engine) == set()
    assert "--apply would create it" in capsys.readouterr().out


def test_check_only_does_not_create_a_missing_sqlite_file(tmp_path):
    db_file = tmp_path / "missing.db"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--database-url", f"sqlite:///{db_file}"],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "--apply would create them" in result.stdout
    assert not db_file.exists()


def test_apply_creates_the_tables_and_reruns_cleanly(sqlite_engine, capsys):
    for _ in range(2):
        with sqlite_engine.begin() as conn:
            migration.migrate(conn, apply=True)

    assert _tables(sqlite_engine) == EXPECTED_TABLES
    assert capsys.readouterr().out.count("[applied] CREATE TABLE") == len(EXPECTED_TABLES)
    with sqlite_engine.connect() as conn:
        assert migration._all_drift(conn) == []


def test_sqlite_history_ddl_rolls_back_with_the_transaction(sqlite_engine):
    with sqlite_engine.connect() as conn:
        transaction = conn.begin()
        migration.migrate(conn, apply=True)
        transaction.rollback()

    assert not _tables(sqlite_engine)


def _app_schema(engine):
    inspector = inspect(engine)
    return {
        name: (
            [(c["name"], str(c["type"]), c["nullable"]) for c in inspector.get_columns(name)],
            sorted(index["name"] for index in inspector.get_indexes(name)),
        )
        for name in Base.metadata.tables
    }


def test_existing_database_keeps_its_tables_and_rows(sqlite_engine):
    _seed_app_data(sqlite_engine)
    before = _app_schema(sqlite_engine)

    with sqlite_engine.begin() as conn:
        migration.migrate(conn, apply=True)

    assert _tables(sqlite_engine) == EXPECTED_TABLES | set(Base.metadata.tables)
    assert _app_schema(sqlite_engine) == before
    with sqlite_engine.connect() as conn:
        assert conn.execute(text("SELECT username FROM users")).scalars().all() == ["existing"]


def test_a_missing_table_is_created_next_to_matching_ones(sqlite_engine):
    history_metadata.create_all(sqlite_engine, tables=[instruments, price_bars])

    with sqlite_engine.begin() as conn:
        migration.migrate(conn, apply=True)

    assert _tables(sqlite_engine) == EXPECTED_TABLES


def test_drifted_table_stops_the_run_before_any_write(sqlite_engine):
    with sqlite_engine.begin() as conn:
        conn.execute(text("CREATE TABLE price_bars (id INTEGER PRIMARY KEY, instrument_id INTEGER, close REAL)"))

    with pytest.raises(SystemExit, match="price_bars columns differ"):
        with sqlite_engine.begin() as conn:
            migration.migrate(conn, apply=True)

    assert _tables(sqlite_engine) == {"price_bars"}


def test_float_price_column_is_drift(sqlite_engine):
    history_metadata.create_all(sqlite_engine)
    with sqlite_engine.begin() as conn:
        conn.execute(text("DROP TABLE fx_rates"))
        conn.execute(text(
            "CREATE TABLE fx_rates (id INTEGER PRIMARY KEY, base_currency VARCHAR(3) NOT NULL, "
            "quote_currency VARCHAR(3) NOT NULL, rate_date DATE NOT NULL, rate FLOAT NOT NULL, "
            "provider VARCHAR(32) NOT NULL, revision INTEGER NOT NULL, "
            "available_at DATETIME NOT NULL, ingested_at DATETIME NOT NULL)"
        ))

    with sqlite_engine.connect() as conn:
        problems = migration.table_drift(conn, fx_rates)

    assert any("fx_rates.rate type" in problem for problem in problems)
    assert any("uq_fx_rates_revision" in problem for problem in problems)
    assert any("ck_fx_rates_rate_positive" in problem for problem in problems)


def test_missing_index_is_drift(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        conn.execute(text("DROP INDEX ix_price_bars_as_of"))

    with pytest.raises(SystemExit, match="ix_price_bars_as_of"):
        with migrated_sqlite.begin() as conn:
            migration.migrate(conn, apply=False)


def test_sqlite_skips_postgres_hardening(sqlite_engine, capsys):
    with sqlite_engine.begin() as conn:
        migration.migrate(conn, apply=True)

    assert "no row level security" in capsys.readouterr().out


# --- constraints and as-of reads (synthetic data) -----------------------------


def _instrument(conn, ticker="SYNA", currency="USD"):
    instrument_id = conn.execute(
        instruments.insert().values(asset_class="equity", currency=currency)
    ).inserted_primary_key[0]
    conn.execute(
        instrument_tickers.insert().values(
            instrument_id=instrument_id, venue="XNYS", ticker=ticker, valid_from=date(2020, 1, 1),
            provider="synthetic", available_at=T0,
        )
    )
    return instrument_id


def _bar(instrument_id, close_price, revision=1, available_at=T0, **overrides):
    row = dict(
        instrument_id=instrument_id, bar_date=date(2026, 1, 5), currency="USD",
        open=Decimal("10"), high=Decimal("12"), low=Decimal("9"), close=Decimal(close_price),
        volume=1000, provider="synthetic", revision=revision, available_at=available_at,
    )
    row.update(overrides)
    return row


def test_as_of_read_returns_the_revision_known_at_that_time(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        instrument_id = _instrument(conn)
        conn.execute(price_bars.insert(), [_bar(instrument_id, "11"), _bar(instrument_id, "11.5", 2, T1)])

    def close_as_of(as_of):
        with migrated_sqlite.connect() as conn:
            return conn.execute(
                select(price_bars.c.close)
                .where(price_bars.c.instrument_id == instrument_id)
                .where(price_bars.c.bar_date == date(2026, 1, 5))
                .where(price_bars.c.available_at <= as_of)
                .order_by(price_bars.c.revision.desc())
                .limit(1)
            ).scalar_one()

    assert close_as_of(T0) == Decimal("11")
    assert close_as_of(T1) == Decimal("11.5")


def test_ticker_reuse_maps_to_different_instruments_by_date(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        old = conn.execute(instruments.insert().values(asset_class="equity", currency="USD")).inserted_primary_key[0]
        new = conn.execute(instruments.insert().values(asset_class="equity", currency="USD")).inserted_primary_key[0]
        conn.execute(
            instrument_tickers.insert(),
            [
                dict(instrument_id=old, venue="XNYS", ticker="REUSE",
                     valid_from=date(2010, 1, 1), valid_to=date(2020, 1, 1),
                     provider="synthetic", available_at=T0),
                dict(instrument_id=new, venue="XNYS", ticker="REUSE", valid_from=date(2020, 1, 1), valid_to=None,
                     provider="synthetic", available_at=T0),
                dict(instrument_id=old, venue="XKRX", ticker="REUSE", valid_from=date(2020, 1, 1), valid_to=None,
                     provider="synthetic", available_at=T0),
            ],
        )

    def owner(on):
        with migrated_sqlite.connect() as conn:
            return conn.execute(
                select(instrument_tickers.c.instrument_id)
                .where(instrument_tickers.c.ticker == "REUSE")
                .where(instrument_tickers.c.venue == "XNYS")
                .where(instrument_tickers.c.valid_from <= on)
                .where((instrument_tickers.c.valid_to.is_(None)) | (instrument_tickers.c.valid_to > on))
            ).scalar_one()

    assert owner(date(2015, 6, 1)) == old
    assert owner(date(2020, 1, 1)) == new


@pytest.mark.parametrize(
    "overrides",
    [
        {"close": Decimal("0")},
        {"low": Decimal("-1")},
        {"high": Decimal("8")},  # below low
        {"volume": -1},
        {"revision": 0},
        {"provider": ""},
        {"currency": "US"},
    ],
)
def test_invalid_bars_are_rejected(migrated_sqlite, overrides):
    with migrated_sqlite.begin() as conn:
        instrument_id = _instrument(conn)

    with pytest.raises(IntegrityError):
        with migrated_sqlite.begin() as conn:
            conn.execute(price_bars.insert().values(**_bar(instrument_id, "11", **overrides)))


def test_close_only_archive_bar_keeps_other_observations_missing(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        instrument_id = _instrument(conn)
        row = _bar(instrument_id, "11", open=None, high=None, low=None, volume=None)
        conn.execute(price_bars.insert().values(**row))
        stored = conn.execute(
            select(price_bars.c.open, price_bars.c.high, price_bars.c.low, price_bars.c.close, price_bars.c.volume)
        ).one()

    assert stored == (None, None, None, Decimal("11"), None)


def test_same_provider_revision_cannot_be_stored_twice(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        instrument_id = _instrument(conn)
        conn.execute(price_bars.insert().values(**_bar(instrument_id, "11")))

    with pytest.raises(IntegrityError):
        with migrated_sqlite.begin() as conn:
            conn.execute(price_bars.insert().values(**_bar(instrument_id, "11.2")))


@pytest.mark.parametrize(
    "table, row",
    [
        (fx_rates, dict(base_currency="USD", quote_currency="KRW", rate_date=date(2026, 1, 5), rate=Decimal("0"))),
        (fx_rates, dict(base_currency="USD", quote_currency="USD", rate_date=date(2026, 1, 5), rate=Decimal("1"))),
        (split_events, dict(instrument_id=1, ex_date=date(2026, 1, 5), numerator=0, denominator=1)),
        (split_events, dict(instrument_id=1, ex_date=date(2026, 1, 5), numerator=2, denominator=2)),
        (instrument_tickers, dict(instrument_id=1, venue="XNYS", ticker="SYNB", valid_from=date(2026, 1, 5),
                                  valid_to=date(2026, 1, 5))),
    ],
)
def test_invalid_rates_splits_and_ranges_are_rejected(migrated_sqlite, table, row):
    with migrated_sqlite.begin() as conn:
        _instrument(conn)

    with pytest.raises(IntegrityError):
        with migrated_sqlite.begin() as conn:
            conn.execute(table.insert().values(**row, provider="synthetic", available_at=T0))


def test_valid_rate_and_split_are_stored(migrated_sqlite):
    with migrated_sqlite.begin() as conn:
        instrument_id = _instrument(conn)
        conn.execute(fx_rates.insert().values(
            base_currency="USD", quote_currency="KRW", rate_date=date(2026, 1, 5), rate=Decimal("1450.1234567890"),
            provider="synthetic", available_at=T0,
        ))
        conn.execute(split_events.insert().values(
            instrument_id=instrument_id, ex_date=date(2026, 1, 5), numerator=2, denominator=1,
            provider="synthetic", available_at=T0,
        ))

    with migrated_sqlite.connect() as conn:
        assert conn.execute(select(fx_rates.c.rate)).scalar_one() == Decimal("1450.1234567890")
        assert conn.execute(select(split_events.c.revision)).scalar_one() == 1


# --- PostgreSQL (disposable database only) ------------------------------------


@pytest.fixture
def pg_schema():
    """A throwaway schema whose new tables grant everything to PUBLIC and to two
    throwaway roles, the way Supabase grants its API roles."""
    url = os.environ.get("AUDIT_POSTGRES_URL")
    if not url:
        pytest.skip("AUDIT_POSTGRES_URL is required for disposable PostgreSQL checks")
    parsed = make_url(url)
    assert parsed.host in {"127.0.0.1", "localhost"} and parsed.database == "stock_game_audit"
    suffix = uuid4().hex
    schema = "audit_" + suffix
    roles = (f"audit_anon_{suffix}", f"audit_authenticated_{suffix}")
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT ALL ON TABLES TO PUBLIC"))
        conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT ALL ON SEQUENCES TO PUBLIC"))
        for role in roles:
            conn.execute(text(f"CREATE ROLE {role} NOLOGIN"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {role}"))
            conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT ALL ON TABLES TO {role}"))
            conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT ALL ON SEQUENCES TO {role}"))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield engine, schema, roles
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            for role in roles:
                conn.execute(text(f"DROP OWNED BY {role}"))
                conn.execute(text(f"DROP ROLE {role}"))
        admin.dispose()


def _role_can_touch(conn, role, relation, sequence=False):
    if sequence:
        return conn.execute(
            text("SELECT has_sequence_privilege(:r, :s, 'USAGE, SELECT, UPDATE')"), {"r": role, "s": relation}
        ).scalar_one()
    return conn.execute(
        text("SELECT has_table_privilege(:r, :t, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')"),
        {"r": role, "t": relation},
    ).scalar_one()


def _rls(conn, relation):
    return conn.execute(
        text("SELECT relrowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"), {"t": relation}
    ).scalar_one()


def test_postgres_check_only_writes_nothing(pg_schema):
    engine, _, roles = pg_schema
    with engine.begin() as conn:
        migration.migrate(conn, apply=False, roles=roles)

    assert _tables(engine) == set()


def test_postgres_fresh_apply_hardens_only_the_history_tables(pg_schema):
    engine, schema, roles = pg_schema
    for _ in range(2):
        with engine.begin() as conn:
            migration.migrate(conn, apply=True, roles=roles)

    assert _tables(engine) == EXPECTED_TABLES
    with engine.connect() as conn:
        assert migration._all_drift(conn) == []
        assert migration.hardening_statements(conn, roles) == []
        for table in HISTORY_TABLES:
            relation = f"{schema}.{table}"
            sequence = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {"t": relation}).scalar_one()
            assert _rls(conn, relation)
            assert migration._grantees(conn, relation, roles) == []
            assert migration._grantees(conn, sequence, roles) == []
            for role in roles:
                assert not _role_can_touch(conn, role, relation)
                assert not _role_can_touch(conn, role, sequence, sequence=True)


def test_postgres_existing_database_keeps_app_tables_grants_and_rows(pg_schema):
    engine, schema, roles = pg_schema
    _seed_app_data(engine)

    with engine.begin() as conn:
        migration.migrate(conn, apply=True, roles=roles)

    assert _tables(engine) == EXPECTED_TABLES | set(Base.metadata.tables)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT username FROM users")).scalars().all() == ["existing"]
        for table in Base.metadata.tables:
            relation = f"{schema}.{table}"
            assert not _rls(conn, relation)
            assert migration._grantees(conn, relation, roles)
            for role in roles:
                assert _role_can_touch(conn, role, relation)


def test_postgres_owner_can_still_write_history_rows(pg_schema):
    engine, _, roles = pg_schema
    with engine.begin() as conn:
        migration.migrate(conn, apply=True, roles=roles)
        instrument_id = _instrument(conn)
        conn.execute(price_bars.insert().values(**_bar(instrument_id, "11")))

    with engine.connect() as conn:
        assert conn.execute(select(price_bars.c.close)).scalar_one() == Decimal("11.000000")


def test_postgres_regranted_privileges_are_revoked_on_rerun(pg_schema):
    engine, schema, roles = pg_schema
    with engine.begin() as conn:
        migration.migrate(conn, apply=True, roles=roles)
        conn.execute(text(f"GRANT SELECT ON {schema}.price_bars TO PUBLIC, {roles[0]}"))
        conn.execute(text(f"ALTER TABLE {schema}.price_bars DISABLE ROW LEVEL SECURITY"))

    with engine.connect() as conn:
        assert len(migration.hardening_statements(conn, roles)) == 2

    with engine.begin() as conn:
        migration.migrate(conn, apply=True, roles=roles)

    with engine.connect() as conn:
        assert migration.hardening_statements(conn, roles) == []


def test_postgres_drift_stops_the_run(pg_schema):
    engine, _, roles = pg_schema
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE instruments (id SERIAL PRIMARY KEY, currency TEXT)"))

    with pytest.raises(SystemExit, match="instruments columns differ"):
        with engine.begin() as conn:
            migration.migrate(conn, apply=True, roles=roles)

    assert _tables(engine) == {"instruments"}
