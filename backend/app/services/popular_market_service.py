import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from threading import Lock
from zoneinfo import ZoneInfo

from app.schemas import TICKER_PATTERN
from app.services.market_data_provider import fetch_market_cap_quotes
from app.services.stock_service import SUPPORTED_KR_EXCHANGES, SUPPORTED_US_EXCHANGES


RANKING_SIZE = 100
REFRESH_RULES = {
    "US": (ZoneInfo("America/New_York"), time(16, 15), "USD", SUPPORTED_US_EXCHANGES),
    "KR": (ZoneInfo("Asia/Seoul"), time(15, 45), "KRW", SUPPORTED_KR_EXCHANGES),
}


@dataclass
class MarketRanking:
    snapshot: dict | None = None
    session: date | None = None
    next_attempt: datetime | None = None
    lock: Lock = field(default_factory=Lock)


_rankings = {market: MarketRanking() for market in REFRESH_RULES}


def get_ranked_stock_name(market: str, ticker: str) -> str | None:
    snapshot = _rankings[market].snapshot
    if snapshot:
        return next((row["name"] for row in snapshot["stocks"] if row["ticker"] == ticker), None)
    return None


def _refresh_session(market: str, now: datetime) -> date:
    tz, refresh_time, _, _ = REFRESH_RULES[market]
    local = now.astimezone(tz)
    day = local.date()
    if local.time() < refresh_time:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _number(value) -> float | None:
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def _make_snapshot(market: str, quotes: list[dict]) -> dict | None:
    _, _, currency, exchanges = REFRESH_RULES[market]
    candidates = []
    for quote in quotes:
        ticker = quote.get("symbol")
        if (
            not isinstance(ticker, str) or not re.fullmatch(TICKER_PATTERN, ticker)
            or quote.get("currency") != currency or quote.get("exchange") not in exchanges
            or quote.get("quoteType") != "EQUITY"
        ):
            continue
        cap = _number(quote.get("marketCap"))
        price = _number(quote.get("regularMarketPrice"))
        timestamp = _number(quote.get("regularMarketTime"))
        if not cap or cap < 0 or not price or price < 0 or not timestamp or not 0 < timestamp < 4_000_000_000:
            continue
        issuer = quote.get("longName")
        issuer_key = issuer.strip().casefold() if isinstance(issuer, str) and issuer.strip() else ticker
        name = next((
            name.strip() for key in ("displayName", "longName", "shortName")
            if isinstance(name := quote.get(key), str) and name.strip()
        ), ticker)
        candidates.append((issuer_key, timestamp, {
            "ticker": ticker,
            "name": name,
            "market_cap": int(cap),
            "price": round(price, 2),
            "change_pct": _number(quote.get("regularMarketChangePercent")),
            "currency": currency,
        }))

    candidates.sort(key=lambda candidate: (-candidate[2]["market_cap"], candidate[2]["ticker"]))
    listings = {}
    issuers = set()
    newest = 0.0
    for issuer, timestamp, row in candidates:
        ticker = row["ticker"]
        if ticker in listings or issuer in issuers:
            continue
        issuers.add(issuer)
        listings[ticker] = {**row, "rank": len(listings) + 1}
        newest = max(newest, timestamp)
        if len(listings) == RANKING_SIZE:
            return {
                "stocks": list(listings.values()),
                "as_of": datetime.fromtimestamp(newest, timezone.utc).isoformat(),
            }
    return None


def get_popular_market(market: str, *, now: datetime | None = None) -> dict | None:
    """Keep the last complete list if a refresh fails or returns older quotes."""
    now = now or datetime.now(timezone.utc)
    session = _refresh_session(market, now)
    ranking = _rankings[market]
    with ranking.lock:
        if ranking.session == session or (ranking.next_attempt and now < ranking.next_attempt):
            return ranking.snapshot

        tz, _, _, exchanges = REFRESH_RULES[market]
        fresh = _make_snapshot(market, fetch_market_cap_quotes(market, exchanges))
        if fresh and (not ranking.snapshot or fresh["as_of"] >= ranking.snapshot["as_of"]):
            ranking.snapshot = fresh
            source_date = datetime.fromisoformat(fresh["as_of"]).astimezone(tz).date()
            if source_date >= session:
                ranking.session = session
                ranking.next_attempt = None
                return ranking.snapshot

        ranking.next_attempt = now + (timedelta(minutes=15) if ranking.snapshot else timedelta(seconds=60))
        return ranking.snapshot
