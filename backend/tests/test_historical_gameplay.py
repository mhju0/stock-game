"""Gameplay, guest transfer, and write retries using a promoted synthetic window."""

from concurrent.futures import ThreadPoolExecutor
import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.historical_ledger_models import historical_commands, historical_positions
from app.historical_session_models import historical_game_sessions
from app.history_models import split_events
from app.main import app
from app.models import User
from app.services.history_ingestion import parse_spec, promote, verify_coverage
from tests.test_historical_game_sessions import migration
from tests.test_history_api import bearer, pinned  # noqa: F401
from tests.test_history_ingestion import _ingest_all, _migrate, _spec
from tests.test_history_storage import pg_schema  # noqa: F401

script = Path(__file__).resolve().parents[1] / "scripts/migrations/008_historical_ledger.py"
spec = importlib.util.spec_from_file_location("historical_ledger_migration", script)
ledger_migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger_migration)
API = "/historical-games"


def setup_body(**changes):
    return {"window_id": 1, "title": "Fund 1", "starting_cash": 10_000_000, **changes}


def send(client, game_id, key, payload, auth):
    return client.post(f"{API}/{game_id}/commands", json=payload,
                       headers={**auth, "Idempotency-Key": key})


@pytest.fixture
def gameplay(pinned, db_engine):
    with db_engine.begin() as conn:
        ledger_migration.migrate(conn, False)
        ledger_migration.migrate(conn, True)
    with db_engine.begin() as conn:
        ledger_migration.migrate(conn, True)
    return pinned


def test_guest_trade_clock_finish_transfer_and_retry(gameplay):
    client = gameplay
    guest = client.post(f"{API}/guest")
    assert guest.status_code == 201
    headers = {"X-Historical-Guest": guest.json()["credential"]}
    start = client.post(API, json=setup_body(), headers=headers)
    assert start.status_code == 201, start.json()
    game = start.json()
    game_id = game["id"]
    order = {"kind": "buy", "symbol": "000001", "quantity": 2, "version": 1}
    fill = send(client, game_id, "first-order", order, headers)
    assert fill.status_code == 200, fill.json()
    assert float(fill.json()["cash"]) < float(game["cash"])
    repeat = send(client, game_id, "first-order", order, headers)
    assert repeat.json() == fill.json()
    assert send(client, game_id, "first-order", {**order, "quantity": 3}, headers).status_code == 409
    assert send(client, game_id, "stale-order", order, headers).status_code == 409

    advance = send(client, game_id, "advance-now", {"kind": "advance", "step": "week", "version": 2}, headers)
    assert advance.status_code == 200, advance.json()
    finish_body = {"kind": "finish", "confirm": True, "version": 3}
    advanced = client.get(f"{API}/{game_id}", headers=headers).json()
    assert len(advanced["trades"]) == 1
    assert advanced["performance"]["benchmark_usd_return"] is not None
    finish = send(client, game_id, "finish-now", finish_body, headers)
    assert finish.status_code == 200, finish.json()
    assert finish.json()["result"]["trading_days"] > 1
    assert finish.json()["result"]["stars"] is not None
    assert finish.json()["result"]["fx_effect"] == 0
    assert send(client, game_id, "after-end", {**order, "version": 4}, headers).status_code == 409
    claim_headers = {**headers, **bearer()}
    assert client.post(f"{API}/claim", headers=claim_headers).status_code == 204
    assert client.post(f"{API}/claim", headers=claim_headers).status_code == 204
    assert client.get(f"{API}/{game_id}", headers=headers).status_code == 401
    assert client.get(f"{API}/{game_id}", headers=bearer(12)).status_code == 404
    assert client.get(f"{API}/{game_id}", headers=bearer()).json()["result"] == finish.json()["result"]
    assert client.delete(f"{API}/{game_id}", headers=bearer()).status_code == 204
    assert client.get(f"{API}/{game_id}", headers=bearer()).status_code == 404


def test_god_cannot_restore_stars_and_daily_is_repeatable(gameplay):
    client = gameplay
    headers = bearer()
    body = setup_body(daily=True)
    first = client.post(API, json=body, headers=headers).json()
    repeat = client.post(API, json=body, headers=headers).json()
    assert first["id"] == repeat["id"]
    game_id = first["id"]
    for seq, command in enumerate((
        {"kind": "god", "enabled": True},
        {"kind": "god", "enabled": False},
        {"kind": "advance", "step": "end"},
        {"kind": "finish", "confirm": True},
    ), start=1):
        result = send(client, game_id, f"command-{seq}", {**command, "version": seq}, headers)
        assert result.status_code == 200, result.json()
    assert result.json()["god_used"] is True
    assert result.json()["result"]["stars"] is None


def test_blind_creation_hides_dates_and_reveals_on_finish(gameplay):
    client = gameplay
    headers = bearer()
    start = client.post(API, json=setup_body(blind=True, random=True), headers=headers).json()
    assert start["start"] is None and start["end"] is None and start["date"] is None
    game_id = start["id"]
    assert send(client, game_id, "enable-god", {"kind": "god", "enabled": True, "version": 1}, headers).status_code == 409
    finish = send(client, game_id, "end-blind", {"kind": "finish", "confirm": True, "version": 1}, headers)
    assert finish.json()["start"].startswith("1997-")


def test_postgres_double_submit_keeps_one_fill(pg_schema):
    from app.database import Base

    engine, _, roles = pg_schema
    Base.metadata.create_all(engine)
    _migrate(engine)
    _ingest_all(engine)
    raw = _spec()
    with engine.begin() as conn:
        migration.migrate(conn, True, roles=roles)
        ledger_migration.migrate(conn, True, roles=roles)
        conn.execute(User.__table__.insert().values(id=11, username="historical-owner"))
        report = verify_coverage(conn, parse_spec(raw))
    window_id = promote(engine, raw, report_sha256=report["sha256"], promoted_by="test")["window_id"]

    def test_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    try:
        client = TestClient(app)
        headers = bearer()
        game = client.post(API, json=setup_body(window_id=window_id), headers=headers).json()
        order = {"kind": "buy", "symbol": "000001", "quantity": 2, "version": 1}

        def submit(_):
            return send(client, game["id"], "same-key", order, headers)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(submit, range(2)))
        assert all(response.status_code == 200 for response in responses)
        with engine.connect() as conn:
            assert len(conn.execute(select(historical_commands)).all()) == 1
            assert conn.execute(select(historical_positions.c.quantity)).scalar_one() == 2
            assert conn.execute(select(historical_game_sessions.c.version)).scalar_one() == 2
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_daily_keeps_original_attempt_after_guest_import(gameplay):
    client = gameplay
    headers = bearer()
    body = setup_body(daily=True)
    account = client.post(API, headers=headers, json=body).json()
    guest = client.post(f"{API}/guest").json()
    guest_auth = {"X-Historical-Guest": guest["credential"]}
    saved = client.post(API, headers=guest_auth, json=body).json()
    assert account["id"] != saved["id"]
    assert client.post(f"{API}/claim", headers={**headers, **guest_auth}).status_code == 204
    resume = client.post(API, headers=headers, json=body)
    assert resume.status_code == 201
    assert resume.json()["id"] == account["id"]
    assert client.get(f"{API}/{saved['id']}", headers=headers).status_code == 200


def test_unranked_god_tools_preserve_fills_and_rewind_the_chart(gameplay):
    client = gameplay
    auth = bearer()
    game = client.post(API, json=setup_body(), headers=auth).json()
    game_id = game["id"]
    cash = {"kind": "god-cash", "cash": 100_000_000, "version": 1}
    assert send(client, game_id, "forbidden-cash", cash, auth).status_code == 403
    actions = (
        {"kind": "buy", "symbol": "000001", "quantity": 4},
        {"kind": "god", "enabled": True},
        {"kind": "advance", "step": "week"},
        {"kind": "god-cash", "cash": 100_000_000},
        {"kind": "god-jump", "date": game["start"]},
    )
    for seq, action in enumerate(actions, start=1):
        response = send(client, game_id, f"god-tool-{seq}", {**action, "version": seq}, auth)
        assert response.status_code == 200, response.json()
    detail = client.get(f"{API}/{game_id}", headers=auth).json()
    assert detail["date"] == game["start"]
    assert float(detail["cash"]) == 100_000_000
    assert len(detail["trades"]) == 1
    assert all(point["date"] <= game["start"] for point in detail["points"])
    assert detail["performance"]["stars"] is None


def test_same_day_trade_is_eligible_for_independent_stars(gameplay):
    headers = bearer()
    game_id = gameplay.post(API, json=setup_body(), headers=headers).json()["id"]
    order = {"kind": "buy", "symbol": "000001", "quantity": 1, "version": 1}
    assert send(gameplay, game_id, "first-day-buy", order, headers).status_code == 200
    finish = {"kind": "finish", "confirm": True, "version": 2}
    response = send(gameplay, game_id, "first-day-end", finish, headers)
    assert response.status_code == 200
    assert response.json()["result"]["checks"] == {"preserved": True, "pace": True, "benchmark": False}


@pytest.mark.parametrize("rewind_only", [False, True])
def test_god_split_round_trip_and_fractional_liquidation(gameplay, db_engine, rewind_only):
    with db_engine.begin() as conn:
        conn.execute(update(split_events).values(numerator=3))
    auth = bearer()
    game = gameplay.post(API, json=setup_body(god_mode=True), headers=auth).json()
    actions = [
        {"kind": "god-jump", "date": "1997-12-22"},
        {"kind": "buy", "symbol": "000001", "quantity": 1},
        {"kind": "god-jump", "date": game["start"]},
    ]
    if not rewind_only:
        actions.append({"kind": "god-jump", "date": "1997-12-22"})
    actions.append({"kind": "sell", "symbol": "000001", **(
        {"close_all": True} if rewind_only else {"quantity": 1}
    )})
    for seq, action in enumerate(actions, start=1):
        response = send(gameplay, game["id"], f"god-split-{seq}", {**action, "version": seq}, auth)
        assert response.status_code == 200, response.json()
    assert gameplay.get(f"{API}/{game['id']}", headers=auth).json()["holdings"] == []


def test_initial_ledger_upgrade_preserves_quantity_and_order_retry(gameplay, db_engine):
    headers = bearer()
    game = gameplay.post(API, json=setup_body(), headers=headers).json()
    order = {"kind": "buy", "symbol": "000001", "quantity": 2, "version": 1}
    original = send(gameplay, game["id"], "first-live-order", order, headers)
    assert original.status_code == 200
    with db_engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE historical_positions DROP COLUMN share_ratio")
        ledger_migration.migrate(conn, False)
        assert "share_ratio" not in {col["name"] for col in inspect(conn).get_columns("historical_positions")}
        ledger_migration.migrate(conn, True)
    with db_engine.begin() as conn:
        ledger_migration.migrate(conn, False)
        assert conn.execute(select(historical_positions.c.share_ratio)).scalar_one() is None
    again = send(gameplay, game["id"], "first-live-order", order, headers)
    assert again.json() == original.json()
    detail = gameplay.get(f"{API}/{game['id']}", headers=headers).json()
    assert float(detail["holdings"][0]["quantity"]) == 2
    assert len(detail["trades"]) == 1
