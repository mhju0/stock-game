import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic

from app.schemas import TICKER_PATTERN
from app.services.market_data_provider import fetch_chart_quotes, fetch_market_cap_quotes
from app.services.stock_service import SUPPORTED_KR_EXCHANGES, SUPPORTED_US_EXCHANGES


RANKING_SIZE = 100
REFRESH_RULES = {
    "US": ("XNYS", "USD", SUPPORTED_US_EXCHANGES),
    "KR": ("XKRX", "KRW", SUPPORTED_KR_EXCHANGES),
}
CLOSING_QUOTE_THRESHOLD = 90
# Quhuo's July 2026 share consolidation left Yahoo's screener with a stale share count.
QUHUO_AUTHORIZED_SHARES = 1_200_000_000
# KRX notices issued after the pinned calendar's schedule was published.
KRX_CLOSE_OVERRIDES = {
    date(2026, 6, 3): None,
    date(2026, 7, 17): None,
    date(2026, 11, 19): time(16, 30),
}


class MarketRankingInProgress(Exception):
    pass


@dataclass
class MarketRanking:
    snapshot: dict | None = None
    session: date | None = None
    next_attempt: datetime | None = None
    lock: Lock = field(default_factory=Lock)


_rankings = {market: MarketRanking() for market in REFRESH_RULES}
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _reference_rankings() -> dict:
    path = Path(__file__).with_name("market_cap_reference.json")
    return {
        market: {**snapshot, "is_reference": True}
        for market, snapshot in json.loads(path.read_text(encoding="utf-8")).items()
    }


def get_market_reference(market: str) -> dict:
    return _reference_rankings()[market]


def get_ranked_stock_name(market: str, ticker: str) -> str | None:
    snapshot = _rankings[market].snapshot
    if snapshot and not snapshot.get("is_reference"):
        return next((row["name"] for row in snapshot["stocks"] if row["ticker"] == ticker), None)
    return None


def _latest_published_close(market: str, now: datetime) -> tuple[date, datetime]:
    from exchange_calendars import get_calendar  # loads pandas, see preload_market_library

    calendar = get_calendar(REFRESH_RULES[market][0])
    local_day = now.astimezone(calendar.tz).date().isoformat()
    session = calendar.date_to_session(local_day, direction="previous")
    while True:
        day = session.date()
        if market == "KR" and day in KRX_CLOSE_OVERRIDES:
            override = KRX_CLOSE_OVERRIDES[day]
            close = datetime.combine(day, override, calendar.tz) if override else None
        else:
            close = calendar.session_close(session).to_pydatetime().astimezone(calendar.tz)
        if close is not None and now >= close + timedelta(minutes=15):
            return day, close
        session = calendar.previous_session(session)


def _reference_quotes(market: str) -> list[dict]:
    """Rebuild the reference companies' rows from chart prices.

    Market cap is the reference snapshot's share count (its market cap over its
    price) times the current price, so share-count changes since then are not seen.
    """
    stocks = get_market_reference(market)["stocks"]
    chart = fetch_chart_quotes([row["ticker"] for row in stocks])
    rows = []
    for row in stocks:
        quote = chart.get(row["ticker"])
        if quote is None:
            continue
        previous = quote["previous_close"]
        rows.append({
            "symbol": row["ticker"],
            "displayName": row["name"],
            "longName": quote["long_name"] or row["name"],
            "quoteType": quote["quote_type"],
            "exchange": quote["exchange"],
            "currency": quote["currency"],
            "marketCap": row["market_cap"] / row["price"] * quote["price"],
            "regularMarketPrice": quote["price"],
            "regularMarketChangePercent": (quote["price"] / previous - 1) * 100 if previous else None,
            "regularMarketTime": quote["time"],
            "marketState": "REGULAR" if quote["trading"] else "CLOSED",
        })
    return rows


def _number(value) -> float | None:
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def _make_snapshot(market: str, quotes: list[dict]) -> tuple[dict, list[float], list[float]] | None:
    _, currency, exchanges = REFRESH_RULES[market]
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
        if ticker == "QH" and cap > price * QUHUO_AUTHORIZED_SHARES:
            continue
        issuer = quote.get("longName")
        issuer_key = issuer.strip().casefold() if isinstance(issuer, str) and issuer.strip() else ticker
        name = next((
            name.strip() for key in ("displayName", "longName", "shortName")
            if isinstance(name := quote.get(key), str) and name.strip()
        ), ticker)
        candidates.append((issuer_key, timestamp, quote.get("marketState") == "REGULAR", {
            "ticker": ticker,
            "name": name,
            "market_cap": int(cap),
            "price": round(price, 2),
            "change_pct": _number(quote.get("regularMarketChangePercent")),
            "currency": currency,
        }))

    candidates.sort(key=lambda candidate: (-candidate[3]["market_cap"], candidate[3]["ticker"]))
    listings = {}
    issuers = set()
    timestamps = []
    closed_timestamps = []
    for issuer, timestamp, trading, row in candidates:
        ticker = row["ticker"]
        if ticker in listings or issuer in issuers:
            continue
        issuers.add(issuer)
        listings[ticker] = {**row, "rank": len(listings) + 1}
        timestamps.append(timestamp)
        if not trading:
            closed_timestamps.append(timestamp)
        if len(listings) == RANKING_SIZE:
            return {
                "stocks": list(listings.values()),
                "as_of": datetime.fromtimestamp(max(timestamps), timezone.utc).isoformat(),
            }, timestamps, closed_timestamps
    return None


def get_popular_market(market: str, *, now: datetime | None = None, require_close: bool = False) -> dict | None:
    """Keep the last complete list if a refresh fails or returns older quotes."""
    started = monotonic()
    now = now or datetime.now(timezone.utc)
    session, close = _latest_published_close(market, now)
    ranking = _rankings[market]

    def available_snapshot():
        return ranking.snapshot if not require_close or ranking.session == session else None

    if not ranking.lock.acquire(blocking=False):
        snapshot = available_snapshot()
        if snapshot is None or snapshot.get("is_reference"):
            raise MarketRankingInProgress
        return snapshot
    try:
        if ranking.session == session or (ranking.next_attempt and now < ranking.next_attempt):
            return available_snapshot()

        _, _, exchanges = REFRESH_RULES[market]
        quotes = fetch_market_cap_quotes(market, exchanges)
        fresh = _make_snapshot(market, quotes)
        if fresh is None:
            # Yahoo can refuse the screener's session crumb in production, so
            # re-price the reference companies from chart data instead.
            logger.warning("Screener gave no usable %s ranking (%d rows); using chart quotes", market, len(quotes))
            fresh = _make_snapshot(market, _reference_quotes(market))
        if fresh:
            snapshot, timestamps, closed_timestamps = fresh
            earliest = (close - timedelta(minutes=2)).timestamp()
            next_day = datetime.combine(session + timedelta(days=1), time.min, close.tzinfo)
            latest = next_day.timestamp()
            if sum(earliest <= stamp < latest for stamp in closed_timestamps) >= CLOSING_QUOTE_THRESHOLD:
                ranking.snapshot = snapshot
                ranking.session = session
                ranking.next_attempt = None
                return snapshot

        if ranking.snapshot is None:
            reference = get_market_reference(market)
            if datetime.fromisoformat(reference["as_of"]) <= now:
                ranking.snapshot = reference
        if fresh:
            if not ranking.snapshot:
                ranking.snapshot = snapshot
            elif ranking.snapshot.get("is_reference"):
                reference_time = datetime.fromisoformat(ranking.snapshot["as_of"]).timestamp()
                received_time = now.timestamp() + (monotonic() - started)
                if sum(reference_time <= stamp <= received_time for stamp in timestamps) >= CLOSING_QUOTE_THRESHOLD:
                    ranking.snapshot = snapshot
            elif snapshot["as_of"] >= ranking.snapshot["as_of"]:
                ranking.snapshot = snapshot

        ranking.next_attempt = now + timedelta(seconds=60)
        return available_snapshot()
    finally:
        ranking.lock.release()
