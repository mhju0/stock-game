"""Adding to the watchlist looks the stock up before the account lock.

The provider can take seconds, and every other write by the account waits on
that lock, so the slow call must not happen while it is held.
"""

from unittest.mock import patch

import pytest

from app.models import Watchlist
from app.routes import watchlist as watchlist_routes

INFO = {"name": "Test Corp", "market": "US", "currency": "USD", "price": 100.0}


@pytest.fixture
def events():
    """Record the order of provider calls and of taking the account lock."""
    log = []
    lock = watchlist_routes.lock_user_for_mutation

    def record_lock(db, user_id):
        log.append("lock")
        return lock(db, user_id)

    def info(ticker):
        log.append("lookup")
        return None if ticker == "NOPE" else INFO

    with patch.object(watchlist_routes, "lock_user_for_mutation", side_effect=record_lock), \
            patch.object(watchlist_routes, "get_stock_info", side_effect=info):
        yield log


def test_add_looks_the_stock_up_before_the_lock(client, auth_headers, events, db_session):
    response = client.post("/watchlist/add?ticker=test", headers=auth_headers)

    assert response.json() == {"status": "success", "ticker": "TEST"}
    assert events[:2] == ["lookup", "lock"]
    row = db_session.query(Watchlist).one()
    assert (row.ticker, row.name, row.market) == ("TEST", "Test Corp", "US")


def test_a_listed_ticker_is_refused_without_a_lookup(client, auth_headers, events):
    client.post("/watchlist/add?ticker=TEST", headers=auth_headers)
    events.clear()

    response = client.post("/watchlist/add?ticker=test", headers=auth_headers)

    assert response.status_code == 400
    assert response.json()["detail"] == "Already in watchlist"
    assert events == ["lock"]


def test_an_unknown_ticker_is_still_not_found(client, auth_headers, events, db_session):
    response = client.post("/watchlist/add?ticker=NOPE", headers=auth_headers)

    assert response.status_code == 404
    assert db_session.query(Watchlist).count() == 0


def test_a_failed_early_lookup_leaves_the_answer_to_the_locked_one(client, auth_headers, db_session):
    answers = iter([RuntimeError("provider down"), INFO])

    def info(_ticker):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with patch.object(watchlist_routes, "get_stock_info", side_effect=info):
        response = client.post("/watchlist/add?ticker=TEST", headers=auth_headers)

    assert response.status_code == 200
    assert db_session.query(Watchlist).count() == 1
