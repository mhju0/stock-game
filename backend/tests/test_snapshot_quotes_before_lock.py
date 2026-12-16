"""A snapshot fetches its rate and prices before the account lock.

The provider can take seconds, and every other write by the account waits on
that lock. A trade takes its snapshot after committing, so this lock is the
one a second trade by the same account would wait on.
"""

from unittest.mock import patch

import pytest

from app.models import Holding, PortfolioSnapshot
from app.services import snapshot_service
from app.services.market_data_provider import ExchangeRateUnavailable
from tests.test_trading import create_game_session, create_session_holding, current_user


@pytest.fixture
def events():
    """Record the order of provider calls and of taking the account lock."""
    log = []
    lock = snapshot_service.lock_user_for_mutation

    def record_lock(db, user_id):
        log.append("lock")
        return lock(db, user_id)

    def rate():
        log.append("rate")
        return 1300.0

    def prices(tickers):
        log.append(("prices", sorted(tickers)))
        return {ticker: 1200.0 for ticker in tickers}

    with patch.object(snapshot_service, "lock_user_for_mutation", side_effect=record_lock), \
            patch.object(snapshot_service, "get_exchange_rate", side_effect=rate), \
            patch.object(snapshot_service, "get_prices_for_tickers", side_effect=prices):
        yield log


@pytest.fixture
def session(db_session, registered_user):
    user = current_user(db_session, registered_user)
    session = create_game_session(db_session, user, cash_krw=1_000_000)
    for ticker in ("KB", "POSCO", "KB"):
        create_session_holding(db_session, user, session, ticker=ticker, quantity=2)
    db_session.commit()
    return session


def test_session_snapshot_fetches_every_quote_before_the_lock(db_session, session, events):
    snapshot = snapshot_service.take_session_snapshot(db_session, session.user_id, session.id)

    assert events[:3] == ["rate", ("prices", ["KB", "POSCO"]), "lock"]
    # The values saved are the ones read under the lock.
    assert events[3:] == ["rate", ("prices", ["KB", "KB", "POSCO"])]
    assert snapshot.exchange_rate == 1300.0
    assert snapshot.total_holdings_value_krw == 3 * 2 * 1200.0


def test_legacy_snapshot_fetches_every_quote_before_the_lock(db_session, registered_user, events):
    user = current_user(db_session, registered_user)
    for ticker in ("KB", "POSCO"):
        db_session.add(Holding(
            user_id=user.id, ticker=ticker, name=ticker, market="KRX", quantity=1, avg_price=1000.0, currency="KRW",
        ))
    db_session.commit()

    snapshot_service.take_snapshot(db_session, user.id)

    assert events[:3] == ["rate", ("prices", ["KB", "POSCO"]), "lock"]
    assert db_session.query(PortfolioSnapshot).filter_by(user_id=user.id, game_session_id=None).count() == 1


@pytest.mark.parametrize("state", ["completed", "archived"])
def test_an_ended_session_is_rejected_without_any_quote(db_session, session, events, state):
    session.status = state
    db_session.commit()

    with pytest.raises(ValueError, match="ended"):
        snapshot_service.take_session_snapshot(db_session, session.user_id, session.id)

    assert events == ["lock"]


def test_a_missing_rate_fails_before_the_lock_is_taken(db_session, session):
    locks = []
    lock = snapshot_service.lock_user_for_mutation

    def record_lock(db, user_id):
        locks.append(user_id)
        return lock(db, user_id)

    with patch.object(snapshot_service, "lock_user_for_mutation", side_effect=record_lock), \
            patch.object(snapshot_service, "get_exchange_rate", side_effect=ExchangeRateUnavailable()) as rate:
        with pytest.raises(ExchangeRateUnavailable):
            snapshot_service.take_session_snapshot(db_session, session.user_id, session.id)

    assert rate.call_count == 1
    assert locks == []
    assert db_session.query(PortfolioSnapshot).count() == 0
