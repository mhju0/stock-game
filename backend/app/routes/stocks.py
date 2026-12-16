from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from app.schemas import SearchQueryPath, TickerPath
from app.services.public_rate_limit import enforce_market_data_rate_limit
from app.services.stock_service import get_stock_history, get_stock_info, search_stocks
from app.services.exchange_service import get_exchange_rate
from app.services.market_service import get_top_30
from app.services.popular_market_service import MarketRankingInProgress, get_market_reference, get_popular_market

# Apply the public market-data throttle to the whole router.
router = APIRouter(
    tags=["stocks"],
    dependencies=[Depends(enforce_market_data_rate_limit)],
)


# IMPORTANT: /stock/search must come BEFORE /stock/{ticker}
# otherwise FastAPI matches "search" as a ticker
@router.get("/stock/search/{query}")
def stock_search(query: SearchQueryPath):
    return search_stocks(query)


@router.get("/stock/{ticker}/history")
def stock_history(ticker: TickerPath, period: str = "1mo"):
    return get_stock_history(ticker, period)


@router.get("/stock/{ticker}")
def stock_info_endpoint(ticker: TickerPath):
    info = get_stock_info(ticker)
    if not info:
        raise HTTPException(status_code=404, detail="Stock not found")
    return info


@router.get("/exchange-rate")
def exchange_rate():
    return {"usd_to_krw": get_exchange_rate()}


@router.get("/market/top30/{market}")
def top_30(market: str):
    """Return quoted symbols from the point-in-time large-cap discovery set.

    The route name is retained for client compatibility; it is not a live
    market-cap ranking.
    """
    if market.upper() not in ("US", "KR"):
        raise HTTPException(status_code=404, detail="Market must be US or KR")
    return get_top_30(market.upper())


@router.get("/market/popular/{market}")
def popular_market(market: Literal["US", "KR"], require_close: bool = False):
    try:
        ranking = get_popular_market(market, require_close=require_close)
    except MarketRankingInProgress:
        raise HTTPException(status_code=503, detail="Market ranking refresh is in progress") from None
    if ranking is None:
        raise HTTPException(status_code=503, detail="Market ranking is temporarily unavailable")
    return ranking


@router.get("/market/popular/{market}/reference")
def market_reference(market: Literal["US", "KR"]):
    return get_market_reference(market)
