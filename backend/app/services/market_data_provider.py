"""Concrete Yahoo market-data boundary.

This module is the only backend location that knows about yfinance, Yahoo's
search HTTP endpoint, or pandas response shapes.  Callers receive normalized
Python values and keep product-specific naming and calculations outside this
boundary.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as dt_time
from typing import Any
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)


class _LazyYfinance:
    """yfinance brings in pandas and is a third of the app's import time, which
    everyone waits for when the host wakes up. It loads on first use instead.
    Every use below already treats an error as "no data", and that covers a
    failed import as well."""

    def __getattr__(self, name):
        import yfinance
        return getattr(yfinance, name)


yf = _LazyYfinance()


def preload_market_library() -> None:
    """Load yfinance off the request path, so the first quote does not pay."""
    try:
        import yfinance  # noqa: F401
    except Exception:
        logger.exception("Market-data library could not be loaded")


PRICE_CACHE_TTL = 300
METADATA_CACHE_TTL = 600
EXCHANGE_RATE_CACHE_TTL = 3600
MARKET_CACHE_TTL = 12 * 3600


# A lookup that resolves to nothing is remembered too, so repeated requests for
# an unresolvable symbol cost one upstream call rather than one each. Kept short
# so a symbol that is only briefly unavailable recovers quickly.
NEGATIVE_CACHE_TTL = 60

# Caching misses means miss keys accumulate, so the caches are bounded. Eviction
# is oldest-inserted-first, which is a rough LRU and enough for this workload.
MAX_CACHE_KEYS = 2000

_price_cache: dict[str, dict[str, Any]] = {}
_metadata_cache: dict[str, dict[str, Any]] = {}
_exchange_rate_cache: dict[str, Any] = {"value": None, "timestamp": 0}
_market_cache: dict[str, dict[str, Any]] = {
    "US": {"data": {}, "timestamp": 0, "session_date": None},
    "KR": {"data": {}, "timestamp": 0, "session_date": None},
}

# Chart and benchmark series are public and were fetched on every request. Rows
# are larger than a quote, so this cache is short-lived and much smaller. Only
# series with data are kept; a failed or empty fetch is always retried.
HISTORY_CACHE_TTL = 60
MAX_HISTORY_CACHE_KEYS = 64
_history_cache: dict[tuple, dict[str, Any]] = {}

_yf_semaphore = threading.Semaphore(4)
_cache_store_lock = threading.Lock()

MARKET_OPEN_CONFIG = {
    "US": {"tz": ZoneInfo("America/New_York"), "open": dt_time(9, 30)},
    "KR": {"tz": ZoneInfo("Asia/Seoul"), "open": dt_time(9, 0)},
}


def _is_fresh(entry: dict, now: float, ttl: float) -> bool:
    """Misses expire on the shorter negative TTL, hits on the full one."""
    effective_ttl = NEGATIVE_CACHE_TTL if entry["value"] is None else ttl
    return now - entry["ts"] < effective_ttl


def _store(cache: dict, key, value: Any, now: float) -> Any:
    # Plain dicts preserve insertion order, so the first key is the oldest.
    with _cache_store_lock:
        if cache is _price_cache and value is None:
            # A concurrent request may have refreshed this ticker while we waited.
            current = cache.get(key)
            if current and current["value"] is not None and _is_fresh(current, time.time(), PRICE_CACHE_TTL):
                return current["value"]
        limit = MAX_HISTORY_CACHE_KEYS if cache is _history_cache else MAX_CACHE_KEYS
        while len(cache) >= limit:
            cache.pop(next(iter(cache)))
        cache[key] = {"value": value, "ts": now}
    return value


def _cached_series(key: tuple, fetch) -> list:
    """Serve a non-empty history series from the short cache, else fetch it."""
    now = time.time()
    cached = _history_cache.get(key)
    if cached and now - cached["ts"] < HISTORY_CACHE_TTL:
        return list(cached["value"])
    series = fetch()
    if series:
        _store(_history_cache, key, series, now)
    return list(series)


def search_equities(query: str) -> list[dict]:
    """Return raw equity matches from Yahoo's search endpoint."""
    try:
        response = requests.get(
            "https://query2.finance.yahoo.com/v1/finance/search",
            params={"q": query, "quotesCount": 10, "newsCount": 0, "listsCount": 0},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=5,
        )
        payload = response.json()
        if not isinstance(payload, dict):
            return []
        quotes = payload.get("quotes", [])
        if not isinstance(quotes, list):
            return []
        return [quote for quote in quotes if isinstance(quote, dict)]
    except Exception:
        return []


def has_fresh_price(ticker: str) -> bool:
    """Whether get_stock_price would answer from the cache right now."""
    cached = _price_cache.get(ticker)
    return bool(cached and _is_fresh(cached, time.time(), PRICE_CACHE_TTL))


def get_stock_price(ticker: str) -> float | None:
    """Only a fresh latest close may be used for trading and valuation."""
    now = time.time()
    cached = _price_cache.get(ticker)
    if cached and _is_fresh(cached, now, PRICE_CACHE_TTL):
        return cached["value"]

    try:
        stock = yf.Ticker(ticker)
        data = stock.history(period="1d")
        if data.empty:
            return _store(_price_cache, ticker, None, now)
        price = round(float(data["Close"].iloc[-1]), 2)
        if not math.isfinite(price) or price <= 0:
            return _store(_price_cache, ticker, None, now)
        return _store(_price_cache, ticker, price, now)
    except Exception:
        return _store(_price_cache, ticker, None, now)


def get_ticker_metadata(ticker: str) -> dict | None:
    """Return cached Yahoo metadata without leaking a yfinance Ticker."""
    now = time.time()
    cached = _metadata_cache.get(ticker)
    if cached and _is_fresh(cached, now, METADATA_CACHE_TTL):
        value = cached["value"]
        return value.copy() if value is not None else None

    try:
        info = yf.Ticker(ticker).info
        if isinstance(info, dict) and info:
            _store(_metadata_cache, ticker, info.copy(), now)
            return info.copy()
        return _store(_metadata_cache, ticker, None, now)
    except Exception:
        pass

    if cached and cached["value"] is not None:
        return cached["value"].copy()
    return _store(_metadata_cache, ticker, None, now)


CHART_PERIODS = {"1d": "1d", "1w": "5d", "1mo": "1mo", "3mo": "3mo", "1y": "1y"}


def get_stock_history(ticker: str, period: str = "1mo") -> list[dict]:
    """Return normalized OHLCV rows for the stock chart endpoint."""
    if period not in CHART_PERIODS:
        period = "1mo"
    rows = _cached_series(("chart", ticker, period), lambda: _fetch_stock_history(ticker, period))
    return [row.copy() for row in rows]


def _fetch_stock_history(ticker: str, period: str) -> list[dict]:
    yf_period = CHART_PERIODS[period]
    try:
        history_kwargs = {"period": yf_period}
        if period == "1d":
            history_kwargs["interval"] = "5m"
        data = yf.Ticker(ticker).history(**history_kwargs)
        if data.empty:
            return []

        result = []
        for date, row in data.iterrows():
            timestamp = date.to_pydatetime() if hasattr(date, "to_pydatetime") else date
            if not all(math.isfinite(float(row[key])) and float(row[key]) > 0 for key in ("Open", "High", "Low", "Close")):
                continue
            if not math.isfinite(float(row["Volume"])) or row["Volume"] < 0:
                continue
            result.append(
                {
                    "date": (
                        timestamp.isoformat(timespec="seconds")
                        if period == "1d"
                        else date.strftime("%Y-%m-%d")
                    ),
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "volume": int(row["Volume"]),
                }
            )
        return result
    except Exception:
        return []


class ExchangeRateUnavailable(RuntimeError):
    """No usable USD/KRW quote within the cache lifetime."""


def _fresh_exchange_rate(now: float) -> float | None:
    cached = _exchange_rate_cache.copy()
    value = cached["value"]
    if (value is not None and math.isfinite(value) and value > 0
            and 0 <= now - cached["timestamp"] < EXCHANGE_RATE_CACHE_TTL):
        return value

    return None


def get_exchange_rate() -> float:
    now = time.time()
    cached = _fresh_exchange_rate(now)
    if cached is not None:
        return cached
    try:
        data = yf.Ticker("KRW=X").history(period="1d")
        rate = round(float(data["Close"].iloc[-1]), 2)
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError("Invalid USD/KRW close")
    except Exception as exc:
        # A parallel refresh may have succeeded during the request.
        cached = _fresh_exchange_rate(time.time())
        if cached is not None:
            return cached
        raise ExchangeRateUnavailable() from exc
    _exchange_rate_cache.update({"value": rate, "timestamp": now})
    return rate


def _close_pair(closes, previous_through: date | None) -> tuple[float, float] | None:
    closes = closes.dropna()
    if closes.empty:
        return None
    current = float(closes.iloc[-1])
    prior = (
        closes.iloc[:-1] if previous_through is None
        else closes[closes.index.date <= previous_through]
    )
    if previous_through is not None and prior.empty:
        return None
    previous = float(prior.iloc[-1]) if not prior.empty else current
    return (current, previous) if all(math.isfinite(v) and v > 0 for v in (current, previous)) else None


def fetch_ticker_closes(
    ticker: str, *, previous_through: date, deadline: float,
) -> tuple[float, float] | None:
    """Read one demo ticker's raw closes using the caller's limited executor."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    try:
        data = yf.Ticker(ticker).history(period="5d", timeout=min(3, remaining), auto_adjust=False)
        return _close_pair(data["Close"], previous_through)
    except Exception:
        return None


def fetch_market_closes(candidates: list[str]) -> dict[str, tuple[float, float]]:
    """Download and normalize current/previous closes for a market batch."""
    try:
        with _yf_semaphore:
            # Five days, not two: Yahoo can return the newest daily row empty,
            # and a long weekend must still leave two usable closes.
            data = yf.download(
                candidates,
                period="5d",
                group_by="ticker",
                threads=4,
                progress=False,
            )
        if data.empty:
            return {}
    except Exception as exc:
        logger.warning("Batch market-data download failed: %s", exc)
        return {}

    result: dict[str, tuple[float, float]] = {}
    for ticker in candidates:
        try:
            if len(candidates) == 1:
                ticker_data = data
            else:
                if ticker not in data.columns.get_level_values(0):
                    continue
                ticker_data = data[ticker]

            pair = _close_pair(ticker_data["Close"], None)
            if pair is not None:
                result[ticker] = pair
        except Exception as exc:
            logger.warning("Skipping malformed market data for %s: %s", ticker, exc)
    return result


def fetch_market_cap_quotes(market: str, exchanges: set[str]) -> list[dict]:
    """Return Yahoo's highest-cap equity candidates for the supported exchanges."""
    try:
        query = yf.EquityQuery("and", [
            yf.EquityQuery("eq", ["region", market.lower()]),
            yf.EquityQuery("is-in", ["exchange", *sorted(exchanges)]),
        ])
        result = yf.screen(query, size=250, sortField="intradaymarketcap", sortAsc=False)
        return [quote for quote in result["quotes"] if isinstance(quote, dict)]
    except Exception as exc:
        logger.warning("Market-cap screener failed for %s: %s", market, exc)
        return []


CHART_QUOTE_WORKERS = 4


def _chart_quote(symbol: str, now: float) -> dict | None:
    try:
        ticker = yf.Ticker(symbol)
        closes = ticker.history(period="5d", auto_adjust=False, timeout=10)["Close"].dropna()
        meta = ticker.get_history_metadata()
        price = float(meta["regularMarketPrice"])
        market_time = meta["regularMarketTime"]
        earlier = closes[closes.index.date < market_time.date()]
        regular = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
        trading = bool(regular) and regular["start"].timestamp() <= now < regular["end"].timestamp()
        return {
            "price": price,
            "previous_close": float(earlier.iloc[-1]) if not earlier.empty else None,
            "time": market_time.timestamp(),
            "trading": trading,
            "exchange": meta.get("exchangeName"),
            "quote_type": meta.get("instrumentType"),
            "currency": meta.get("currency"),
            "long_name": meta.get("longName"),
        }
    except Exception:
        return None


def fetch_chart_quotes(symbols: list[str]) -> dict[str, dict]:
    """Return each symbol's latest regular-session quote from Yahoo's chart data.

    Chart requests work without Yahoo's session crumb, which the screener and the
    quote endpoint need and which Yahoo sometimes refuses to the production host.
    A symbol that fails is retried once and then left out.
    """
    if not symbols:
        return {}
    now = time.time()
    quotes: dict[str, dict] = {}
    missing = list(symbols)
    for _ in range(2):
        with ThreadPoolExecutor(CHART_QUOTE_WORKERS) as pool:
            for symbol, quote in zip(missing, pool.map(lambda s: _chart_quote(s, now), missing)):
                if quote is not None:
                    quotes[symbol] = quote
        missing = [symbol for symbol in missing if symbol not in quotes]
        if not missing:
            break
    if missing:
        logger.warning("Chart quotes missing for %d of %d symbols", len(missing), len(symbols))
    return quotes


def _is_trading_day(local_now: datetime) -> bool:
    return local_now.weekday() < 5


def _session_date_if_open(market: str) -> str | None:
    cfg = MARKET_OPEN_CONFIG[market]
    local_now = datetime.now(cfg["tz"])
    if not _is_trading_day(local_now):
        return None
    market_open = local_now.replace(
        hour=cfg["open"].hour,
        minute=cfg["open"].minute,
        second=0,
        microsecond=0,
    )
    if local_now >= market_open:
        return local_now.date().isoformat()
    return None


def refresh_market_closes(market: str, candidates: list[str]) -> dict[str, tuple[float, float]]:
    data = fetch_market_closes(candidates)
    if data:
        _market_cache[market].update(
            {
                "data": data,
                "timestamp": time.time(),
                "session_date": _session_date_if_open(market),
            }
        )
    return data


def get_market_closes(market: str, candidates: list[str]) -> dict[str, tuple[float, float]]:
    cached = _market_cache[market]
    session_date = _session_date_if_open(market)
    session_needs_refresh = session_date is not None and cached.get("session_date") != session_date
    if (
        cached["data"]
        and time.time() - cached["timestamp"] < MARKET_CACHE_TTL
        and not session_needs_refresh
    ):
        return cached["data"]
    refresh_market_closes(market, candidates)
    return cached["data"]


def get_close_history(symbol: str, start: str) -> list[tuple[Any, float]]:
    """Return dated closes for benchmark calculations."""
    return _cached_series(("closes", symbol, start), lambda: _fetch_close_history(symbol, start))


def _fetch_close_history(symbol: str, start: str) -> list[tuple[Any, float]]:
    try:
        data = yf.Ticker(symbol).history(start=start)
        if data.empty:
            return []
        return [(date, float(row["Close"])) for date, row in data.iterrows()
                if math.isfinite(float(row["Close"])) and float(row["Close"]) > 0]
    except Exception:
        return []
