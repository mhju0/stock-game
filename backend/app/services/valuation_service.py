import math

from app.services.stock_service import get_stock_price, get_stock_info


def resolved_sector(info: dict | None, holding_sector: str | None) -> str | None:
    """Prefer enriched get_stock_info (static + Yahoo) over DB snapshot. Returns None if unknown."""
    i = info or {}
    s = i.get("sector")
    if s and s != "Unknown":
        return s
    if holding_sector and holding_sector != "Unknown":
        return holding_sector
    return None


def resolved_industry(info: dict | None, holding_industry: str | None) -> str | None:
    i = info or {}
    s = i.get("industry")
    if s and s != "Unknown":
        return s
    if holding_industry and holding_industry != "Unknown":
        return holding_industry
    return None


def get_prices_for_tickers(tickers: list[str]) -> dict[str, float | None]:
    unique = list(dict.fromkeys(tickers))
    return {ticker: get_stock_price(ticker) for ticker in unique}


def get_infos_for_tickers(tickers: list[str]) -> dict[str, dict]:
    """Metadata (sector, industry, names) for tickers whose prices callers fetch
    separately with get_prices_for_tickers. Skipping the info lookup's own price
    decoration avoids a second provider call per ticker when a stale cached
    price cannot be refreshed."""
    unique = list(dict.fromkeys(tickers))
    result: dict[str, dict] = {}
    for ticker in unique:
        result[ticker] = get_stock_info(ticker, include_price=False) or {}
    return result


def compute_holdings_value_krw(
    holdings,
    rate: float | None,
    prices: dict[str, float | None] | None = None,
) -> float:
    if prices is None:
        prices = get_prices_for_tickers([h.ticker for h in holdings])

    holdings_value_krw = 0.0
    for h in holdings:
        price = prices.get(h.ticker)
        if price is None or not math.isfinite(price) or price <= 0:
            raise ValueError(f"Missing market price for {h.ticker}")
        value = price * h.quantity
        if h.currency == "USD":
            if rate is None:
                raise ValueError("Missing exchange rate")
            value *= rate
        holdings_value_krw += value

    if not math.isfinite(holdings_value_krw):
        raise ValueError("Invalid market price valuation")
    return holdings_value_krw


def compute_session_total_value_krw(
    session,
    holdings,
    rate: float | None,
    prices: dict[str, float | None] | None = None,
) -> float:
    """Compute a session-scoped total using GameSession.cash_* and scoped holdings."""
    holdings_value_krw = compute_holdings_value_krw(holdings, rate, prices)
    cash_krw = session.cash_krw or 0.0
    cash_usd = session.cash_usd or 0.0
    if cash_usd and rate is None:
        raise ValueError("Missing exchange rate")
    total = cash_krw + (cash_usd * rate if cash_usd else 0.0) + holdings_value_krw
    if not math.isfinite(total):
        raise ValueError("Invalid market price valuation")
    return total


def valuation_available(holdings, rate: float | None, prices: dict) -> bool:
    if rate is not None and (not math.isfinite(rate) or rate <= 0):
        return False
    return all(
        (h.currency != "USD" or rate is not None) and
        prices.get(h.ticker) is not None
        and math.isfinite(prices[h.ticker]) and prices[h.ticker] > 0
        and math.isfinite(prices[h.ticker] * h.quantity * (rate if h.currency == "USD" else 1))
        for h in holdings
    )


def valuation_fields(available: bool) -> dict:
    return {
        "valuation_available": available,
        "valuation_unavailable_reason": None if available else "missing_market_prices",
    }
