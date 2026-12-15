"""Development funds go to the game session that owns the cash, and only to it."""

from unittest.mock import patch

import pytest

from app.models import PortfolioSnapshot
from tests.test_game import create_session, current_user
from tests.test_trading import krw_stock


@pytest.fixture
def dev_tools(monkeypatch):
    monkeypatch.setenv("ENABLE_DEV_TOOLS", "true")
    monkeypatch.setattr("app.routes.admin.get_exchange_rate", lambda: 1300.0)


def snapshot(db_session, user, session, value=1_000_000.0):
    row = PortfolioSnapshot(
        user_id=user.id, game_session_id=session.id if session else None, total_value_krw=value,
        total_holdings_value_krw=0.0, cash_krw=value, cash_usd=0.0, exchange_rate=1250.0,
    )
    db_session.add(row)
    db_session.flush()
    return row


def post(client, auth_headers, action, currency, amount):
    return client.post(f"/admin/{action}-funds", json={"currency": currency, "amount": amount}, headers=auth_headers)


def test_funds_are_credited_to_the_current_session_and_survive_a_trade(
    client, auth_headers, registered_user, db_session, dev_tools,
):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user, cash_krw=1_000_000)
    db_session.commit()

    added = post(client, auth_headers, "add", "KRW", 500_000)

    assert added.status_code == 200
    assert added.json()["balance"]["krw"] == 1_500_000
    db_session.refresh(session)
    assert session.cash_krw == 1_500_000
    assert session.starting_balance_krw == 1_500_000

    # The trade path rewrites the legacy balance from session cash; the added
    # funds must still be there afterwards.
    with patch("app.services.trading_service.get_stock_info", return_value=krw_stock(1000.0)), \
            patch("app.services.trading_service.take_session_snapshot"):
        bought = client.post(
            f"/game/sessions/{session.id}/trade/buy", json={"ticker": "KB", "quantity": 100}, headers=auth_headers,
        )
    assert bought.status_code == 200
    db_session.refresh(session)
    db_session.refresh(user)
    assert session.cash_krw == user.balance_krw == 1_400_000


def test_only_the_current_sessions_snapshots_move(client, auth_headers, registered_user, db_session, dev_tools):
    user = current_user(db_session, registered_user)
    other = create_session(db_session, user, title="Older", is_active=False, start_offset_days=-5)
    session = create_session(db_session, user, cash_krw=1_000_000, cash_usd=100.0)
    mine, theirs, legacy = (snapshot(db_session, user, scope) for scope in (session, other, None))
    db_session.commit()

    assert post(client, auth_headers, "add", "USD", 10).status_code == 200

    for row in (mine, theirs, legacy):
        db_session.refresh(row)
    db_session.refresh(session)
    assert session.cash_usd == 110.0
    assert session.starting_balance_krw == 1_000_000 + 10 * 1300.0
    assert (mine.cash_usd, mine.total_value_krw) == (10.0, 1_000_000 + 10 * 1250.0)
    assert (theirs.cash_usd, theirs.total_value_krw) == (0.0, 1_000_000)
    assert (legacy.cash_usd, legacy.total_value_krw) == (0.0, 1_000_000)


def test_removing_more_than_the_session_holds_changes_nothing(
    client, auth_headers, registered_user, db_session, dev_tools,
):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user, cash_krw=1_000)
    row = snapshot(db_session, user, session)
    db_session.commit()

    refused = post(client, auth_headers, "remove", "KRW", 5_000)
    assert (refused.status_code, refused.json()["detail"]) == (400, "Not enough KRW")
    assert post(client, auth_headers, "remove", "USD", 1).json()["detail"] == "Not enough USD"
    assert post(client, auth_headers, "add", "EUR", 1).json()["detail"] == "Only KRW and USD supported"
    db_session.rollback()
    db_session.refresh(session)
    db_session.refresh(row)
    assert session.cash_krw == 1_000
    assert row.cash_krw == 1_000_000

    removed = post(client, auth_headers, "remove", "KRW", 400)
    assert removed.status_code == 200 and removed.json()["removed"] == 400
    db_session.refresh(session)
    assert session.cash_krw == 600
