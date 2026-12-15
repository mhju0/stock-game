"""Session-scoped historical data, including real point-in-time listing dates."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.schemas import MAX_DB_INT
from app.services.historical_session_service import (
    HistoricalOwner, get_historical_guest, get_owned_historical_session,
)
from app.services.history_service import historical_market, require_historical_schema
from app.services.public_rate_limit import enforce_market_data_rate_limit

router = APIRouter(
    prefix="/history", tags=["history"], dependencies=[Depends(enforce_market_data_rate_limit)],
)


optional_bearer = HTTPBearer(auto_error=False)


def get_historical_owner(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(optional_bearer)],
    guest_credential: Annotated[str | None, Header(alias="X-Historical-Guest", min_length=32, max_length=128)] = None,
) -> HistoricalOwner:
    require_historical_schema(db)
    if request.headers.get("Authorization") is not None and guest_credential is not None:
        raise HTTPException(status_code=400, detail="Choose one historical identity")
    if guest_credential is not None:
        guest = get_historical_guest(db, guest_credential)
        if guest["claimed_user_id"] is not None:
            raise HTTPException(status_code=401, detail="Guest saves were transferred")
        return HistoricalOwner(guest_id=guest["id"])
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    user = get_current_user(request, credentials, db)
    return HistoricalOwner(user_id=user.id)


@router.get("/universe")
def universe(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    owner: Annotated[HistoricalOwner, Depends(get_historical_owner)],
    session_id: Annotated[int, Query(gt=0, le=MAX_DB_INT)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
    search: Annotated[str, Query(max_length=80)] = "",
    prices: bool = False,
):
    response.headers["Cache-Control"] = "private, no-store"
    session = get_owned_historical_session(db, owner, session_id)
    market = historical_market(db, session)
    query = search.strip().casefold()
    rows = [row for row in market.universe() if
            not query or query in row["symbol"].casefold() or query in row["name"].casefold()]
    page = rows[offset:offset + limit]
    quotes = market.quotes(page) if prices else {}
    return {
        "as_of": market.label_date(market.day),
        "items": [{**market.public_asset(row), **quotes.get(row["instrument_id"], {})} for row in page],
        "total": len(rows),
    }


@router.get("/{ticker:path}")
def history(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    owner: Annotated[HistoricalOwner, Depends(get_historical_owner)],
    ticker: Annotated[str, Path(min_length=1, max_length=20)],
    session_id: Annotated[int, Query(gt=0, le=MAX_DB_INT)],
    start: date | None = None,
    end: date | None = None,
    venue: Annotated[str | None, Query(max_length=12)] = None,
    future: bool = False,
    limit: Annotated[int, Query(ge=1, le=400)] = 120,
):
    response.headers["Cache-Control"] = "private, no-store"
    session = get_owned_historical_session(db, owner, session_id)
    market = historical_market(db, session, end, future=future)
    if market.blind and (start is not None or venue is not None):
        raise HTTPException(status_code=422, detail="Absolute filters are unavailable in Blind Mode")
    if start and start > market.day:
        raise HTTPException(status_code=422, detail="Start exceeds the available date")
    asset = market.asset(ticker, venue)
    earliest = max(start or market.spec.start, market.spec.start)
    if market.blind:
        earliest = session["sim_start"]
    rate = market.rate()
    benchmark = None if market.blind else market.benchmark_close()
    return {
        "as_of": market.label_date(market.day),
        "asset": market.public_asset(asset),
        "bars": [
            {"date": market.label_date(row.bar_date), "close": row.close}
            for row in market.bars(asset["instrument_id"], earliest, limit=limit)
        ],
        "benchmark": [
            {"date": market.label_date(row.bar_date), "close": row.close}
            for row in market.benchmark_bars(earliest, limit=limit)
        ] if not market.blind else [],
        "benchmark_close": {"date": benchmark.bar_date, "close": benchmark.close} if benchmark else None,
        "fx": None if rate is None or market.blind else {
            "date": rate.rate_date, "rate": rate.rate, "provider": rate.provider,
        },
    }
