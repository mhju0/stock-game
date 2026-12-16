import math
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import literal, select, union_all
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Holding, PortfolioSnapshot, Transaction, User
from app.schemas import PageOffset, SessionId
from app.services.exchange_service import get_exchange_rate
from app.services.market_data_provider import ExchangeRateUnavailable
from app.services.game_session_service import get_owned_session
from app.services.portfolio_compatibility import (
    ensure_session_cash_for_read,
    holdings_query,
    legacy_starting_value_krw,
    read_current_session,
    resolve_compatibility_session_id,
    session_starting_value_krw,
    snapshots_query,
    transactions_query,
)
from app.services.valuation_service import (
    get_infos_for_tickers,
    get_prices_for_tickers,
    resolved_industry,
    resolved_sector,
    valuation_available,
    valuation_fields,
)

router = APIRouter(tags=["portfolio"])


def _format_holdings(holdings: list[Holding]) -> list[dict]:
    tickers = [h.ticker for h in holdings]
    prices = get_prices_for_tickers(tickers)
    infos = get_infos_for_tickers(tickers)
    result = []
    for h in holdings:
        current_price = prices.get(h.ticker)
        info = infos.get(h.ticker) or {}
        unrealized_pnl = (
            (current_price - h.avg_price) * h.quantity
            if current_price is not None
            else None
        )
        result.append(
            {
                "ticker": h.ticker,
                "name": h.name,
                "market": h.market,
                "sector": resolved_sector(info, h.sector),
                "industry": resolved_industry(info, h.industry),
                "quantity": h.quantity,
                "avg_price": h.avg_price,
                "current_price": current_price,
                "currency": h.currency,
                "unrealized_pnl": round(unrealized_pnl, 2) if unrealized_pnl is not None else None,
                "total_value": (
                    round(current_price * h.quantity, 2)
                    if current_price is not None
                    else None
                ),
            }
        )
    return result


def _format_transactions(transactions: list[Transaction]) -> list[dict]:
    return [
        {
            "id": t.id,
            "ticker": t.ticker,
            "name": t.name,
            "market": t.market,
            "transaction_type": t.transaction_type,
            "quantity": t.quantity,
            "price": t.price,
            "currency": t.currency,
            "sector": t.sector,
            "industry": t.industry,
            "total_amount": t.total_amount,
            "realized_pnl": t.realized_pnl,
            "created_at": t.created_at.isoformat(),
        }
        for t in transactions
    ]


def _format_snapshots(snapshots: list[PortfolioSnapshot]) -> list[dict]:
    return [
        {
            "total_value_krw": s.total_value_krw,
            "total_holdings_value_krw": s.total_holdings_value_krw,
            "cash_krw": s.cash_krw,
            "cash_usd": s.cash_usd,
            "exchange_rate": s.exchange_rate,
            "created_at": s.created_at.isoformat(),
        }
        for s in snapshots
    ]


def _display_rate() -> float | None:
    try:
        return get_exchange_rate()
    except ExchangeRateUnavailable:
        return None


def _account_snapshot_marks(scoped, now: datetime):
    """The saved values an account summary compares today's total with.

    Returns the value 7, 30 and 365 days ago (the first snapshot on or after
    that moment, else the newest one) and the newest snapshot from before
    today (UTC), which only counts once a second snapshot exists. A long
    session holds tens of thousands of hourly snapshots, so each of these is
    found through the index, and all of them in one statement, instead of
    every row being loaded.
    """
    columns = scoped.with_entities(
        PortfolioSnapshot.id, PortfolioSnapshot.created_at, PortfolioSnapshot.total_value_krw,
    )
    oldest_first = (PortfolioSnapshot.created_at.asc(), PortfolioSnapshot.id.asc())
    newest_first = (PortfolioSnapshot.created_at.desc(), PortfolioSnapshot.id.desc())
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def mark(name: str, order, *criteria):
        picked = columns.filter(*criteria).order_by(*order).limit(1).subquery()
        return select(literal(name).label("mark"), picked.c.id, picked.c.created_at, picked.c.total_value_krw)

    marks = {row.mark: row for row in scoped.session.execute(union_all(
        mark("latest", newest_first),
        mark("oldest", oldest_first),
        mark("previous", newest_first, PortfolioSnapshot.created_at < today),
        *(
            mark(str(days), oldest_first, PortfolioSnapshot.created_at >= now - timedelta(days=days))
            for days in (7, 30, 365)
        ),
    ))}
    latest = marks.get("latest")
    if latest is None:
        return {7: None, 30: None, 365: None}, None
    values = {days: (marks.get(str(days)) or latest).total_value_krw for days in (7, 30, 365)}
    only_one = marks["oldest"].id == latest.id
    return values, None if only_one else marks.get("previous")


def _build_account_response(
    *,
    cash_krw: float,
    cash_usd: float,
    holdings: list[Holding],
    snapshots,
    starting_value: float | None,
    rate: float | None,
    starting_date: datetime | None = None,
) -> dict:
    prices = get_prices_for_tickers([h.ticker for h in holdings])

    available = (not cash_usd or rate is not None) and valuation_available(holdings, rate, prices)
    missing_prices = set()
    holdings_value_krw = 0.0
    holdings_value_usd = 0.0
    for h in holdings:
        price = prices.get(h.ticker)
        if price is None or not math.isfinite(price) or price <= 0:
            missing_prices.add(h.currency)
            continue
        if h.currency == "KRW":
            holdings_value_krw += price * h.quantity
        else:
            holdings_value_usd += price * h.quantity

    holdings_value_total_krw = holdings_value_krw
    total_krw = cash_krw + holdings_value_krw
    if rate is not None:
        holdings_value_total_krw += holdings_value_usd * rate
        total_krw += (cash_usd + holdings_value_usd) * rate

    def calc_change(past_value):
        if past_value is None or past_value == 0:
            return None
        return round(((total_krw - past_value) / past_value) * 100, 2)

    def calc_change_amount(past_value):
        if past_value is None:
            return None
        return round(total_krw - past_value, 2)

    past_values, prev_snapshot = _account_snapshot_marks(snapshots, datetime.now(timezone.utc))
    week_val, month_val, year_val = past_values[7], past_values[30], past_values[365]
    daily_prev = prev_snapshot.total_value_krw if prev_snapshot else starting_value

    response = {
        "balance_krw": cash_krw,
        "balance_usd": cash_usd,
        "holdings_value_krw": round(holdings_value_krw, 2),
        "holdings_value_usd": round(holdings_value_usd, 2),
        "holdings_value_total_krw": round(holdings_value_total_krw, 2),
        "total_value_krw": round(total_krw, 2),
        "exchange_rate": rate,
        "starting_value": starting_value,
        "total_return_pct": (
            round(((total_krw - starting_value) / starting_value) * 100, 2)
            if starting_value
            else (0 if starting_value == 0 else None)
        ),
        "daily_change_basis": "previous_snapshot" if prev_snapshot else "starting_value",
        "daily_change_reference_date": (prev_snapshot.created_at.isoformat() if prev_snapshot else starting_date.isoformat() if starting_date else None),
        "daily_change_krw": calc_change_amount(daily_prev),
        "daily_change_pct": (
            round(((total_krw - daily_prev) / daily_prev) * 100, 2) if daily_prev else (0 if daily_prev == 0 else None)
        ),
        "change_1w": calc_change(week_val),
        "change_1w_krw": calc_change_amount(week_val),
        "change_1m": calc_change(month_val),
        "change_1m_krw": calc_change_amount(month_val),
        "change_1y": calc_change(year_val),
        "change_1y_krw": calc_change_amount(year_val),
        "change_all": (
            round(((total_krw - starting_value) / starting_value) * 100, 2)
            if starting_value
            else (0 if starting_value == 0 else None)
        ),
        "change_all_krw": calc_change_amount(starting_value),
    }
    response.update(valuation_fields(available))
    if not available:
        for key in response:
            if key not in {"balance_krw", "balance_usd", "exchange_rate", "starting_value",
                            "valuation_available", "valuation_unavailable_reason", "daily_change_basis", "daily_change_reference_date"}:
                response[key] = None
        # Native subtotals do not depend on FX or quotes in the other currency.
        for currency, subtotal in (("KRW", holdings_value_krw), ("USD", holdings_value_usd)):
            if currency not in missing_prices and math.isfinite(subtotal):
                response[f"holdings_value_{currency.lower()}"] = round(subtotal, 2)
    return response



@router.get("/game/sessions/{session_id}/portfolio/account")
def get_session_account(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    ensure_session_cash_for_read(db, session, current_user)
    rate = _display_rate()
    holdings = holdings_query(db, current_user.id, session.id).all()
    snapshots = snapshots_query(db, current_user.id, session.id)
    return _build_account_response(
        cash_krw=session.cash_krw or 0.0,
        cash_usd=session.cash_usd or 0.0,
        holdings=holdings,
        snapshots=snapshots,
        starting_value=session_starting_value_krw(session, rate),
        starting_date=session.start_date,
        rate=rate,
    )


@router.get("/portfolio/account")
def get_account(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_id = current_user.id
    session = read_current_session(db, current_user)
    game_session_id = resolve_compatibility_session_id(
        db,
        user_id,
        session,
        (Holding,),
    )
    holdings = holdings_query(db, user_id, game_session_id).all()
    snapshots = snapshots_query(db, user_id, game_session_id)
    rate = _display_rate()

    if session and game_session_id == session.id:
        cash_krw = session.cash_krw or 0.0
        cash_usd = session.cash_usd or 0.0
        starting_value = session_starting_value_krw(session, rate)
    else:
        cash_krw = current_user.balance_krw
        cash_usd = current_user.balance_usd
        starting_value = legacy_starting_value_krw(session)

    return _build_account_response(
        cash_krw=cash_krw,
        cash_usd=cash_usd,
        holdings=holdings,
        snapshots=snapshots,
        starting_value=starting_value,
        starting_date=session.start_date if session else None,
        rate=rate,
    )


@router.get("/game/sessions/{session_id}/portfolio/holdings")
def get_session_holdings(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    holdings = holdings_query(db, current_user.id, session.id).all()
    return _format_holdings(holdings)


@router.get("/portfolio/holdings")
def get_holdings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = read_current_session(db, current_user)
    game_session_id = resolve_compatibility_session_id(
        db,
        current_user.id,
        session,
        (Holding,),
    )
    holdings = holdings_query(db, current_user.id, game_session_id).all()
    return _format_holdings(holdings)


@router.get("/game/sessions/{session_id}/portfolio/transactions")
def get_session_transactions(
    session_id: SessionId,
    limit: int = 200,
    offset: PageOffset = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    transactions = (
        transactions_query(db, current_user.id, session.id)
        .order_by(Transaction.created_at.desc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 1000)))
        .all()
    )
    return _format_transactions(transactions)


@router.get("/portfolio/transactions")
def get_transactions(
    limit: int = 200,
    offset: PageOffset = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = read_current_session(db, current_user)
    game_session_id = resolve_compatibility_session_id(
        db,
        current_user.id,
        session,
        (Transaction,),
    )
    transactions = (
        transactions_query(db, current_user.id, game_session_id)
        .order_by(Transaction.created_at.desc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 1000)))
        .all()
    )
    return _format_transactions(transactions)


@router.get("/game/sessions/{session_id}/portfolio/snapshots")
def get_session_snapshots(
    session_id: SessionId,
    limit: int = 500,
    offset: PageOffset = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    snapshots = (
        snapshots_query(db, current_user.id, session.id)
        .order_by(PortfolioSnapshot.created_at.asc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 5000)))
        .all()
    )
    return _format_snapshots(snapshots)


@router.get("/portfolio/snapshots")
def get_snapshots(
    limit: int = 500,
    offset: PageOffset = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = read_current_session(db, current_user)
    game_session_id = resolve_compatibility_session_id(
        db,
        current_user.id,
        session,
        (PortfolioSnapshot,),
    )
    snapshots = (
        snapshots_query(db, current_user.id, game_session_id)
        .order_by(PortfolioSnapshot.created_at.asc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 5000)))
        .all()
    )
    return _format_snapshots(snapshots)
