"""Sell and exchange fetch their quote before the account lock, as buy does.

The provider can take seconds, and every other write by the account waits on
that lock, so the slow call must not happen while it is held.
"""

from unittest.mock import patch

import pytest

from app.models import Transaction
from app.services import trading_service
from app.services.market_data_provider import ExchangeRateUnavailable
from tests.test_trading import create_game_session, create_session_holding, current_user

KEY = "5c2d8f31-1b77-4e0a-9a43-2f6f0c9d7e10"


@pytest.fixture
def traded_session(db_session, registered_user):
    user = current_user(db_session, registered_user)
    session = create_game_session(db_session, user, cash_krw=1_000_000)
    create_session_holding(db_session, user, session, quantity=5)
    db_session.commit()
    return session


@pytest.fixture
def events():
    """Record the order of provider calls and of taking the account lock."""
    log = []
    lock = trading_service._load_user

    def record_lock(db, user_id):
        log.append("lock")
        return lock(db, user_id)

    def price(_ticker):
        log.append("quote")
        return 1200.0

    def rate():
        log.append("quote")
        return 1300.0

    with patch.object(trading_service, "_load_user", side_effect=record_lock), \
            patch.object(trading_service, "get_stock_price", side_effect=price), \
            patch.object(trading_service, "get_exchange_rate", side_effect=rate), \
            patch.object(trading_service, "take_session_snapshot"):
        yield log


def test_sell_fetches_the_price_before_the_lock(client, auth_headers, traded_session, events):
    response = client.post(
        f"/game/sessions/{traded_session.id}/trade/sell",
        json={"ticker": "KB", "quantity": 1}, headers=auth_headers,
    )
    assert response.status_code == 200
    assert events[:2] == ["quote", "lock"]
    assert response.json()["transaction"]["price"] == 1200.0


def test_exchange_fetches_the_rate_before_the_lock(client, auth_headers, traded_session, events):
    response = client.post(
        f"/game/sessions/{traded_session.id}/trade/exchange",
        json={"from_currency": "KRW", "to_currency": "USD", "amount": 130_000}, headers=auth_headers,
    )
    assert response.status_code == 200
    assert events[:2] == ["quote", "lock"]
    assert response.json()["exchange"]["rate"] == 1300.0


def test_a_resent_sell_needs_no_market_data(client, auth_headers, traded_session, events, db_session):
    path = f"/game/sessions/{traded_session.id}/trade/sell"
    headers = {**auth_headers, "Idempotency-Key": KEY}
    first = client.post(path, json={"ticker": "KB", "quantity": 1}, headers=headers)
    events.clear()

    second = client.post(path, json={"ticker": "KB", "quantity": 1}, headers=headers)

    assert second.json() == {**first.json(), "replayed": True}
    assert events == []
    assert db_session.query(Transaction).filter_by(game_session_id=traded_session.id).count() == 1


def test_a_failed_early_lookup_leaves_the_decision_to_the_locked_read(client, auth_headers, traded_session):
    """The early lookup is only a cache warm-up: its failure is never the answer."""
    answers = iter([RuntimeError("provider down"), 1200.0])

    def price(_ticker):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(trading_service, "get_stock_price", side_effect=price), \
            patch.object(trading_service, "take_session_snapshot"):
        response = client.post(
            f"/game/sessions/{traded_session.id}/trade/sell",
            json={"ticker": "KB", "quantity": 1}, headers=auth_headers,
        )
    assert response.status_code == 200


def test_an_unavailable_rate_is_still_reported(client, auth_headers, traded_session, db_session):
    with patch.object(trading_service, "get_exchange_rate", side_effect=ExchangeRateUnavailable()):
        response = client.post(
            f"/game/sessions/{traded_session.id}/trade/exchange",
            json={"from_currency": "KRW", "to_currency": "USD", "amount": 130_000}, headers=auth_headers,
        )
    assert response.status_code == 503
    db_session.rollback()
    assert db_session.query(Transaction).filter_by(game_session_id=traded_session.id).count() == 0


def test_an_exchange_asks_once_when_the_rate_is_unavailable(client, auth_headers, traded_session):
    with patch.object(trading_service, "get_exchange_rate", side_effect=ExchangeRateUnavailable()) as rate:
        response = client.post(
            f"/game/sessions/{traded_session.id}/trade/exchange",
            json={"from_currency": "KRW", "to_currency": "USD", "amount": 130_000}, headers=auth_headers,
        )
    assert response.status_code == 503
    assert rate.call_count == 1


@pytest.mark.parametrize("ended, expected", [(True, 400), (False, 404)], ids=["ended", "missing"])
def test_an_outage_does_not_hide_why_a_session_cannot_exchange(
    client, auth_headers, traded_session, db_session, ended, expected,
):
    session_id = traded_session.id
    if ended:
        traded_session.status = "completed"
        db_session.commit()
    else:
        session_id += 1000
    with patch.object(trading_service, "get_exchange_rate", side_effect=ExchangeRateUnavailable()):
        response = client.post(
            f"/game/sessions/{session_id}/trade/exchange",
            json={"from_currency": "KRW", "to_currency": "USD", "amount": 130_000}, headers=auth_headers,
        )
    assert response.status_code == expected
