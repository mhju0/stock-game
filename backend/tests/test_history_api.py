"""Historical reads against promoted synthetic market data."""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from app.auth import create_access_token
from app.historical_session_models import historical_game_sessions, historical_guests
from app.history_models import price_bars
from app.models import User
from app.services.historical_session_service import guest_credential_digest
from app.services.history_ingestion import parse_spec, promote, verify_coverage
from tests.test_historical_game_sessions import game_values, migration
from tests.test_history_ingestion import _ingest_all, _migrate, _spec

GUEST = "guest-token-used-only-in-the-pytest-fixture"
AS_OF = date(1997, 11, 14)


@pytest.fixture
def pinned(db_engine, client):
    _migrate(db_engine)
    _ingest_all(db_engine)
    with db_engine.begin() as conn:
        migration.migrate(conn, True)
        conn.execute(User.__table__.insert(), [
            {"id": 11, "username": "history-owner"}, {"id": 12, "username": "someone-else"},
        ])
        conn.execute(historical_guests.insert().values(
            id=1, credential_digest=guest_credential_digest(GUEST),
        ))
        sample = conn.execute(select(price_bars).where(price_bars.c.bar_date == AS_OF)).first()
        row = dict(sample._mapping)
        del row["id"]
        row.update(
            revision=20, available_at=datetime(1997, 11, 15, 12, tzinfo=timezone.utc),
            close=999999, high=None, low=None, open=None,
        )
        conn.execute(price_bars.insert().values(**row))
    raw = _spec()
    with db_engine.connect() as conn:
        report = verify_coverage(conn, parse_spec(raw))
    window = promote(db_engine, raw, report_sha256=report["sha256"], promoted_by="test")["window_id"]
    with db_engine.begin() as conn:
        defaults = game_values(sim_start=date(1997, 11, 3), sim_date=AS_OF,
                               sim_end=date(1997, 12, 31), dataset_version=window)
        conn.execute(historical_game_sessions.insert().values(**defaults, id=1, user_id=11))
        conn.execute(historical_game_sessions.insert().values(**defaults, id=2, guest_id=1, blind=True))
        conn.execute(historical_game_sessions.insert().values(
            **defaults, id=3, user_id=11, god_mode=True, god_used=True,
        ))
    return client


def bearer(user=11):
    return {"Authorization": f"Bearer {create_access_token(user, 'history-owner')}"}


def test_listings_and_bars_respect_session_bound(pinned):
    universe = pinned.get("/history/universe?session_id=1", headers=bearer())
    assert universe.status_code == 200
    assert universe.headers["cache-control"] == "private, no-store"
    assets = {asset["symbol"]: asset for asset in universe.json()["items"]}
    assert assets["000001"]["listed_on"] == "1975-06-11"
    assert "000003" not in assets
    assert pinned.get("/history/000003?session_id=1", headers=bearer()).status_code == 404
    response = pinned.get("/history/000001?session_id=1&end=1997-12-15", headers=bearer())
    assert response.status_code == 200
    data = response.json()
    assert data["as_of"] == AS_OF.isoformat()
    assert data["bars"] and data["benchmark"]
    for series in (data["bars"], data["benchmark"]):
        assert all(point["date"] <= AS_OF.isoformat() and point["close"] != 999999 for point in series)
    assert data["fx"]["date"] == AS_OF.isoformat()


def test_narrowing_and_god_access(pinned):
    before = pinned.get("/history/000001?session_id=1&end=1997-11-04", headers=bearer())
    assert before.json()["as_of"] == "1997-11-04"
    denied = pinned.get("/history/000001?session_id=1&future=true", headers=bearer())
    assert denied.status_code == 403
    allowed = pinned.get("/history/000003?session_id=3&future=true", headers=bearer())
    assert allowed.status_code == 200
    assert allowed.json()["as_of"] == "1997-12-31"


def test_owner_and_blind_boundaries(pinned):
    guest = {"X-Historical-Guest": GUEST}
    assert pinned.get("/history/universe?session_id=1", headers=guest).status_code == 404
    assert pinned.get("/history/universe?session_id=2", headers=bearer()).status_code == 404
    assert pinned.get("/history/universe?session_id=1", headers=bearer(12)).status_code == 404
    assert pinned.get("/history/universe?session_id=2", headers={**guest, **bearer()}).status_code == 400
    assert pinned.get("/history/universe?session_id=2", headers={"X-Historical-Guest": "x" * 40}).status_code == 401
    universe = pinned.get("/history/universe?session_id=2", headers=guest).json()
    assert universe["as_of"] == 11
    assert all(asset["listed_on"] is None and asset["venue"] is None for asset in universe["items"])
    assert "Fixture" not in str(universe)
    alias = universe["items"][0]["symbol"]
    detail = pinned.get(f"/history/{alias}?session_id=2", headers=guest).json()
    assert detail["fx"] is None
    assert detail["benchmark"] == []
    assert detail["benchmark_close"] is None
    assert all(isinstance(point["date"], int) and point["date"] >= 0 for point in detail["bars"])
    assert pinned.get(f"/history/{alias}?session_id=2&end=1997-11-05", headers=guest).status_code == 422
    assert pinned.get("/history/000001?session_id=2", headers=guest).status_code == 404


def test_history_fails_closed_before_schema_is_available(client):
    assert client.get("/history/universe?session_id=1", headers=bearer()).status_code == 503
    assert client.get("/health/db").status_code == 200
