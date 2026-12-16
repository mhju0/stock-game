import logging
import math

from sqlalchemy.orm import Session
from app.models import GameSession, User, Holding, PortfolioSnapshot
from app.services.exchange_service import get_exchange_rate
from app.services.game_session_service import (
    ensure_session_cash_initialized,
    get_active_sessions,
    get_current_session,
    get_owned_session,
    lock_user_for_mutation,
    resolve_session_lifecycle_state,
)
from app.services.portfolio_compatibility import resolve_legacy_preferred_session_id

logger = logging.getLogger(__name__)
from app.services.valuation_service import (
    get_prices_for_tickers,
    compute_holdings_value_krw,
    compute_session_total_value_krw,
)


def _create_snapshot(
    db: Session,
    *,
    user_id: int,
    total_value_krw: float,
    total_holdings_value_krw: float,
    cash_krw: float,
    cash_usd: float,
    exchange_rate: float,
    game_session_id: int | None = None,
) -> PortfolioSnapshot:
    if not all(math.isfinite(value) for value in (
        total_value_krw, total_holdings_value_krw, cash_krw, cash_usd, exchange_rate
    )) or exchange_rate <= 0:
        raise ValueError("Invalid market price valuation")
    snapshot = PortfolioSnapshot(
        user_id=user_id,
        game_session_id=game_session_id,
        total_value_krw=round(total_value_krw, 2),
        total_holdings_value_krw=round(total_holdings_value_krw, 2),
        cash_krw=cash_krw,
        cash_usd=cash_usd,
        exchange_rate=exchange_rate,
    )
    db.add(snapshot)
    db.commit()
    return snapshot


def _take_legacy_user_snapshot(db: Session, user: User) -> PortfolioSnapshot:
    rate = get_exchange_rate()

    holdings = db.query(Holding).filter(Holding.user_id == user.id).populate_existing().all()
    prices = get_prices_for_tickers([h.ticker for h in holdings])
    holdings_value_krw = compute_holdings_value_krw(holdings, rate, prices)
    total_value_krw = user.balance_krw + (user.balance_usd * rate) + holdings_value_krw

    return _create_snapshot(
        db,
        user_id=user.id,
        total_value_krw=total_value_krw,
        total_holdings_value_krw=holdings_value_krw,
        cash_krw=user.balance_krw,
        cash_usd=user.balance_usd,
        exchange_rate=rate,
    )


def _warm_quotes(db: Session, user_id: int, game_session_id: int | None = None) -> None:
    """Fetch the rate and prices a snapshot needs before the account lock is taken.

    The provider can take seconds, and every other write by the account waits
    on that lock. The values are discarded: the reads under the lock still
    decide the snapshot, now usually from the cache. A rate that cannot be
    fetched is raised from here, since the snapshot cannot be valued without
    it and asking again under the lock would only hold the lock for another
    provider timeout. Without a session id this covers every holding of the
    user, which is what a legacy snapshot values.
    """
    query = db.query(Holding.ticker).filter(Holding.user_id == user_id)
    if game_session_id is not None:
        query = query.filter(Holding.game_session_id == game_session_id)
    tickers = [ticker for (ticker,) in query.distinct()]
    get_exchange_rate()
    get_prices_for_tickers(tickers)


def take_session_snapshot(db: Session, user_id: int, game_session_id: int) -> PortfolioSnapshot:
    """Create a portfolio snapshot for one game session.

    Session cash is initialized from the legacy User.balance_* fields only when
    GameSession.cash_* is still null. Holdings are scoped by both user_id and
    game_session_id so multiple game sessions cannot bleed into each other.
    """
    # An ended or missing session is rejected under the lock without any quote,
    # so only a session that looks active is worth warming.
    session = db.query(GameSession).filter(
        GameSession.id == game_session_id, GameSession.user_id == user_id
    ).first()
    if session is not None and resolve_session_lifecycle_state(session) == "active":
        _warm_quotes(db, user_id, game_session_id)
    return _take_locked_session_snapshot(db, user_id, game_session_id)


def _take_locked_session_snapshot(db: Session, user_id: int, game_session_id: int) -> PortfolioSnapshot:
    user = lock_user_for_mutation(db, user_id)
    session = get_owned_session(db, user, game_session_id, for_update=True)
    if resolve_session_lifecycle_state(session) != "active":
        raise ValueError("Cannot snapshot an ended game session")
    ensure_session_cash_initialized(session, user)
    rate = get_exchange_rate()

    holdings = (
        db.query(Holding)
        .filter(Holding.user_id == user_id, Holding.game_session_id == game_session_id)
        .populate_existing().all()
    )
    prices = get_prices_for_tickers([h.ticker for h in holdings])
    holdings_value_krw = compute_holdings_value_krw(holdings, rate, prices)
    total_value_krw = compute_session_total_value_krw(session, holdings, rate, prices)
    if resolve_session_lifecycle_state(session) != "active":
        raise ValueError("Cannot snapshot an ended game session")

    return _create_snapshot(
        db,
        user_id=user_id,
        game_session_id=game_session_id,
        total_value_krw=total_value_krw,
        total_holdings_value_krw=holdings_value_krw,
        cash_krw=session.cash_krw or 0.0,
        cash_usd=session.cash_usd or 0.0,
        exchange_rate=rate,
    )


def take_snapshot(db: Session, user_id: int) -> PortfolioSnapshot:
    """Compatibility wrapper for existing user-level snapshot callers.

    If the user's active/current session has fully scoped holdings, this writes
    a session-scoped snapshot. If no current session exists, or if old runtime
    paths have created unscoped holdings, it preserves the legacy user-level
    snapshot behavior for compatibility.
    """
    _warm_quotes(db, user_id)
    user = lock_user_for_mutation(db, user_id)
    session = get_current_session(db, user)
    game_session_id = resolve_legacy_preferred_session_id(
        db,
        user_id,
        session,
        (Holding,),
    )
    if game_session_id is not None:
        return _take_locked_session_snapshot(db, user_id, game_session_id)

    return _take_legacy_user_snapshot(db, user)


def run_snapshot_batch(db: Session) -> int:
    """Snapshot every user's portfolio for the hourly loop.

    Snapshots ALL of a user's active sessions (multi-active-game is supported),
    falling back to the legacy user-level snapshot when a user has no active
    session. Each user is isolated in its own try/except so one failure never
    aborts snapshots for the rest of the batch. Returns the number of users
    snapshotted successfully.
    """
    users = db.query(User).all()
    ok = 0
    for user in users:
        try:
            sessions = get_active_sessions(db, user)
            if sessions:
                for session in sessions:
                    take_session_snapshot(db, user_id=user.id, game_session_id=session.id)
            else:
                take_snapshot(db, user_id=user.id)
            ok += 1
        except Exception:
            db.rollback()
            logger.warning("Snapshot failed for user %s", user.id, exc_info=True)
    logger.info("Portfolio snapshots saved for %d/%d users", ok, len(users))
    return ok
