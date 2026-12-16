from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, Watchlist
from app.auth import get_current_user
from app.schemas import TickerPath, TickerQuery
from app.services.public_rate_limit import enforce_market_data_rate_limit
from app.services.stock_service import get_stock_info
from app.services.game_session_service import lock_user_for_mutation
from app.services.valuation_service import get_prices_for_tickers

router = APIRouter(prefix="/watchlist", tags=["watchlist"])

# Only the two routes that reach the market-data provider are throttled;
# contains/remove are pure database reads and must stay usable regardless.
@router.get("/", dependencies=[Depends(enforce_market_data_rate_limit)])
def get_watchlist(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    items = db.query(Watchlist).filter(Watchlist.user_id == current_user.id).all()
    prices = get_prices_for_tickers([item.ticker for item in items])
    result = []
    for item in items:
        price = prices.get(item.ticker)
        result.append({
            "id": item.id,
            "ticker": item.ticker,
            "name": item.name,
            "market": item.market,
            "price": price,
            "currency": "KRW" if item.market == "KRX" else "USD",
        })
    return result


@router.get("/contains")
def contains_watchlist_item(ticker: TickerQuery, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ticker = ticker.upper()
    item = db.query(Watchlist).filter(
        Watchlist.user_id == current_user.id,
        func.upper(Watchlist.ticker) == ticker
    ).first()
    return {"ticker": ticker, "in_watchlist": bool(item)}

def _listed(db: Session, user_id: int, ticker: str) -> Watchlist | None:
    return db.query(Watchlist).filter(
        Watchlist.user_id == user_id,
        func.upper(Watchlist.ticker) == ticker
    ).first()


@router.post("/add", dependencies=[Depends(enforce_market_data_rate_limit)])
def add_to_watchlist(ticker: TickerQuery, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ticker = ticker.upper()
    # Look the stock up before the account lock: the provider can take seconds
    # and every other write by the account waits on that lock. The lookup under
    # the lock still decides the answer, by then from the cache. A ticker that
    # is already listed is refused under the lock without any lookup.
    if not _listed(db, current_user.id, ticker):
        try:
            get_stock_info(ticker)
        except Exception:
            pass
    current_user = lock_user_for_mutation(db, current_user.id)
    existing = _listed(db, current_user.id, ticker)
    if existing:
        raise HTTPException(status_code=400, detail="Already in watchlist")

    info = get_stock_info(ticker)
    if not info:
        raise HTTPException(status_code=404, detail="Stock not found")

    item = Watchlist(
        user_id=current_user.id,
        ticker=ticker,
        name=info["name"],
        market=info["market"],
    )
    db.add(item)
    db.commit()
    return {"status": "success", "ticker": ticker}

@router.delete("/remove/{ticker}")
def remove_from_watchlist(ticker: TickerPath, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    current_user = lock_user_for_mutation(db, current_user.id)
    ticker = ticker.upper()
    item = db.query(Watchlist).filter(
        Watchlist.user_id == current_user.id,
        func.upper(Watchlist.ticker) == ticker
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Not in watchlist")
    db.delete(item)
    db.commit()
    return {"status": "success", "ticker": ticker}