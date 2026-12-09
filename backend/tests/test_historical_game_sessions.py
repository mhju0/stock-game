"""Migration and owner boundaries for historical saves."""

from datetime import date
import importlib.util
from pathlib import Path

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.historical_session_models import (
    HISTORICAL_SESSION_TABLES, historical_game_sessions, historical_guests,
)
from app.history_ingestion_models import playable_windows
from app.models import User
from app.routes.users import delete_user
from app.services.historical_session_service import (
    HistoricalOwner, get_historical_guest, get_owned_historical_session, guest_credential_digest,
)
from tests.test_history_ingestion import _migrate
from tests.test_history_storage import pg_schema  # noqa: F401

script = Path(__file__).resolve().parents[1] / "scripts/migrations/007_historical_game_sessions.py"
spec = importlib.util.spec_from_file_location("historical_game_session_migration", script)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

DAY = date(1997, 12, 3)


def prepare(engine):
    Base.metadata.create_all(engine)
    _migrate(engine)
    with engine.begin() as conn:
        conn.execute(User.__table__.insert().values(id=1, username="existing", balance_krw=321))
        conn.execute(User.__table__.insert().values(id=2, username="other", balance_krw=123))
        conn.execute(text(
            "INSERT INTO game_sessions "
            "(id, user_id, starting_balance_krw, duration_days, start_date, end_date, final_value_krw) "
            "VALUES (7, 1, 100, 2, '1997-12-01', '1997-12-03', 230)"
        ))


def apply(engine, roles=migration.storage.API_ROLES):
    with engine.begin() as conn:
        migration.migrate(conn, False, roles=roles)
        assert not set(HISTORICAL_SESSION_TABLES) & set(inspect(conn).get_table_names())
    for apply_changes in (True, True, False):
        with engine.begin() as conn:
            migration.migrate(conn, apply_changes, roles=roles)


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'stock_game.db'}")
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    prepare(engine)
    apply(engine)
    yield engine
    engine.dispose()


def assert_legacy_rows(engine):
    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT id, balance_krw FROM users ORDER BY id"
        )).all() == [(1, 321), (2, 123)]
        assert conn.execute(text(
            "SELECT id, user_id, starting_balance_krw, final_value_krw FROM game_sessions"
        )).all() == [(7, 1, 100, 230)]


def add_window(conn):
    conn.execute(playable_windows.insert().values(
        id=1, market="KR", currency="KRW", start_date=DAY, end_date=DAY,
        status="promoted", spec="{}", pins="{}", report_sha256="a" * 64, promoted_by="test",
    ))


def game_values(**changes):
    return dict({
        "dataset_version": 1, "title": "Fund", "market": "KR", "currency": "KRW",
        "sim_start": DAY, "sim_date": DAY, "sim_end": DAY,
        "starting_cash": 100, "cash": 100,
    }, **changes)


def test_sqlite_repeatable_and_keeps_legacy_rows(engine):
    assert set(HISTORICAL_SESSION_TABLES) <= set(inspect(engine).get_table_names())
    assert_legacy_rows(engine)


def test_historical_owners_are_disjoint(engine):
    guest_token = "guest-credential-fixture"
    with engine.begin() as conn:
        add_window(conn)
        conn.execute(historical_guests.insert().values(
            id=1, credential_digest=guest_credential_digest(guest_token)
        ))
        conn.execute(historical_game_sessions.insert().values(**game_values(id=1, user_id=1)))
        conn.execute(historical_game_sessions.insert().values(**game_values(id=2, guest_id=1)))

    with Session(engine) as db:
        account = HistoricalOwner(user_id=1)
        guest = HistoricalOwner(guest_id=get_historical_guest(db, guest_token)["id"])
        assert get_owned_historical_session(db, account, 1)["user_id"] == 1
        assert get_owned_historical_session(db, guest, 2)["guest_id"] == 1
        for owner, session_id in ((guest, 1), (account, 2), (HistoricalOwner(user_id=2), 1)):
            with pytest.raises(HTTPException) as denied:
                get_owned_historical_session(db, owner, session_id)
            assert denied.value.status_code == 404
        with pytest.raises(HTTPException) as denied:
            get_historical_guest(db, "another-guest")
        assert denied.value.status_code == 401


@pytest.mark.parametrize("changes", [
    {}, {"user_id": 1, "guest_id": 1}, {"user_id": 1, "god_mode": True},
    {"user_id": 1, "sim_date": date(1997, 12, 4)}, {"user_id": 1, "status": "completed"},
])
def test_invalid_sessions_are_rejected(engine, changes):
    with pytest.raises(IntegrityError), engine.begin() as conn:
        add_window(conn)
        conn.execute(historical_game_sessions.insert().values(**game_values(**changes)))


def test_postgres_repeatable_hardened_and_keeps_legacy_rows(pg_schema):
    engine, schema, roles = pg_schema
    prepare(engine)
    apply(engine, roles)
    assert_legacy_rows(engine)
    with engine.connect() as conn:
        assert migration.storage.hardening_statements(conn, roles, tables=HISTORICAL_SESSION_TABLES) == []
        for table in HISTORICAL_SESSION_TABLES:
            assert conn.execute(text(
                "SELECT relrowsecurity FROM pg_class WHERE oid = CAST(:name AS regclass)"
            ), {"name": f"{schema}.{table}"}).scalar_one()
        assert not conn.execute(select(historical_game_sessions)).all()


@pytest.mark.parametrize("changes", [{"user_id": 91}, {"guest_id": 91}, {"user_id": 1, "dataset_version": 91}])
def test_sqlite_rejects_orphaned_historical_saves(engine, changes):
    with pytest.raises(IntegrityError, match="FOREIGN KEY"), engine.begin() as conn:
        add_window(conn)
        conn.execute(historical_game_sessions.insert().values(**game_values(**changes)))


def test_postgres_account_deletion_cascades_historical_saves(pg_schema):
    engine, _, roles = pg_schema
    prepare(engine)
    apply(engine, roles)
    with engine.begin() as conn:
        add_window(conn)
        conn.execute(historical_guests.insert().values(
            id=1, credential_digest=guest_credential_digest("claimed"), claimed_user_id=1,
        ))
        conn.execute(historical_game_sessions.insert().values(**game_values(id=1, user_id=1)))
        conn.execute(historical_game_sessions.insert().values(**game_values(id=2, user_id=2)))
        conn.execute(historical_game_sessions.insert().values(**game_values(id=3, guest_id=1)))
    with Session(engine) as db:
        owner = db.get(User, 1)
        assert delete_user(1, db, owner) == {"status": "success"}
        assert db.execute(select(historical_game_sessions.c.id)).scalars().all() == [2]
        assert not db.execute(select(historical_guests)).all()
