from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest

from app.services import popular_market_service as market_service
from app.services import stock_service


@pytest.fixture(autouse=True)
def no_chart_fallback(monkeypatch):
    monkeypatch.setattr(market_service, "fetch_chart_quotes", lambda _: {})


def quotes(at, *, market="US"):
    currency, exchange = ("USD", "NMS") if market == "US" else ("KRW", "KSC")
    return [
        {
            "symbol": f"S{i}" if market == "US" else f"{i:06d}.KS",
            "longName": f"Company {i}",
            "quoteType": "EQUITY",
            "exchange": exchange,
            "currency": currency,
            "marketCap": (i + 1) * 1000,
            "regularMarketPrice": 100.0,
            "regularMarketChangePercent": 1.5,
            "regularMarketTime": int(at.timestamp()),
        }
        for i in range(120)
    ]


def test_popular_api_returns_100_ranked_listings_per_market(client, monkeypatch):
    closes = {
        "US": datetime.fromisoformat("2026-12-01T16:00:00-05:00"),
        "KR": datetime.fromisoformat("2026-12-01T15:30:00+09:00"),
    }
    monkeypatch.setattr(market_service, "_latest_published_close", lambda market, _: (closes[market].date(), closes[market]))
    rows = {market: quotes(close, market=market) for market, close in closes.items()}
    rows["US"] += [
        {**rows["US"][-1], "symbol": "OTHER"},
        {**rows["US"][-1], "symbol": "OTC", "exchange": "PNK", "marketCap": 123456789},
        {**rows["US"][-1], "symbol": "QH", "marketCap": 283_451_326_464, "regularMarketPrice": 3.22},
    ]
    monkeypatch.setattr(market_service, "_rankings", {m: market_service.MarketRanking() for m in rows})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda market, _: rows[market])

    for market, currency in (("US", "USD"), ("KR", "KRW")):
        response = client.get(f"/market/popular/{market}")
        assert response.status_code == 200
        stocks = response.json()["stocks"]
        assert len(stocks) == len({row["ticker"] for row in stocks}) == 100
        assert [row["rank"] for row in stocks] == list(range(1, 101))
        assert [row["market_cap"] for row in stocks] == sorted(
            (row["market_cap"] for row in stocks), reverse=True,
        )
        assert {row["currency"] for row in stocks} == {currency}
        assert "OTC" not in {row["ticker"] for row in stocks}
        assert "QH" not in {row["ticker"] for row in stocks}
        assert sum(row["name"] == "Company 119" for row in stocks) == 1


def test_reference_endpoint_serves_both_markets_without_a_refresh(client, monkeypatch):
    def unexpected_refresh(*args):
        pytest.fail("A reference request must not call the provider")

    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", unexpected_refresh)
    for market in ("US", "KR"):
        response = client.get(f"/market/popular/{market}/reference")
        assert response.status_code == 200
        reference = response.json()
        assert reference["is_reference"] is True
        assert len(reference["stocks"]) == 100


def test_us_cache_refreshes_after_local_close_and_reuses_last_good_list(monkeypatch):
    # Daylight saving puts 16:15 ET at 20:15 UTC in June.
    friday = datetime(2026, 6, 26, 20, 1, tzinfo=timezone.utc)
    monday_before_close = datetime(2026, 6, 29, 19, 59, tzinfo=timezone.utc)
    monday_after_close = datetime(2026, 6, 29, 20, 20, tzinfo=timezone.utc)
    calls = []
    monday = quotes(monday_after_close)

    def provider(market, _):
        calls.append(market)
        return {1: quotes(friday), 2: monday[:1], 3: monday}.get(len(calls))

    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", provider)
    first = market_service.get_popular_market("US", now=friday.replace(minute=20))
    assert market_service.get_popular_market("US", now=monday_before_close) is first
    assert market_service.get_popular_market("US", now=monday_after_close) is first
    assert market_service.get_popular_market("US", now=monday_after_close.replace(second=30)) is first
    latest = market_service.get_popular_market("US", now=monday_after_close.replace(minute=40))
    assert latest["as_of"] == monday_after_close.isoformat()
    assert calls == ["US", "US", "US"]


def test_ranked_us_listing_has_a_detail_fallback_when_metadata_is_down(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: quotes(now))
    monkeypatch.setattr(stock_service.market_data_provider, "get_ticker_metadata", lambda _: None)
    monkeypatch.setattr(stock_service, "get_stock_price", lambda _: 99.0)
    monkeypatch.setattr(stock_service, "_info_cache", {})

    assert market_service.get_popular_market("US", now=now)
    stock = stock_service.get_stock_info("S119")
    assert stock["name"] == "Company 119"
    assert stock["price"] == 99.0
    assert stock_service.get_stock_info("S0") is None


def test_delayed_quotes_do_not_finish_the_session_refresh(monkeypatch):
    monday = datetime(2026, 6, 29, 20, 20, tzinfo=timezone.utc)
    delayed = quotes(monday.replace(hour=19, minute=50))
    delayed[-1]["regularMarketTime"] = int(monday.replace(minute=1).timestamp())
    confirmed = quotes(monday.replace(minute=0))
    fetches = iter([delayed, confirmed])
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: next(fetches))

    first = market_service.get_popular_market("US", now=monday)
    assert market_service.get_popular_market("US", now=monday, require_close=True) is None
    latest = market_service.get_popular_market("US", now=monday.replace(minute=40), require_close=True)
    assert first["as_of"] == monday.replace(minute=1).isoformat()
    assert latest["as_of"] == monday.replace(minute=0).isoformat()
    assert market_service.get_popular_market("US", now=monday.replace(minute=45)) is latest


def test_early_us_close_uses_the_exchange_calendar(monkeypatch):
    # Friday after Thanksgiving closes at 13:00 ET instead of 16:00 ET.
    early_close = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: quotes(early_close))

    ranking = market_service.get_popular_market("US", now=early_close.replace(minute=20), require_close=True)
    assert ranking["as_of"] == early_close.isoformat()


def test_next_trading_day_quotes_do_not_confirm_previous_close(monkeypatch):
    monday_close = datetime(2026, 6, 29, 20, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: quotes(monday_close))

    assert market_service.get_popular_market(
        "US", now=monday_close.replace(minute=10), require_close=True,
    ) is None
    verified = market_service.get_popular_market(
        "US", now=monday_close.replace(minute=20), require_close=True,
    )
    assert verified["as_of"] == monday_close.isoformat()


def test_krx_closures_and_delayed_close_follow_exchange_notices():
    at = datetime.fromisoformat
    for holiday, preceding in (
        ("2026-06-03T07:20:00+00:00", "2026-06-02"),
        ("2026-07-17T07:20:00+00:00", "2026-07-16"),
        ("2026-11-19T07:10:00+00:00", "2026-11-18"),
    ):
        session, _ = market_service._latest_published_close("KR", at(holiday))
        assert session.isoformat() == preceding
    session, close = market_service._latest_published_close("KR", at("2026-11-19T07:50:00+00:00"))
    assert session.isoformat() == "2026-11-19"
    assert close == at("2026-11-19T07:30:00+00:00")


def test_quotes_indicating_active_trading_do_not_confirm_a_close(monkeypatch):
    monday = datetime(2026, 6, 29, 20, 20, tzinfo=timezone.utc)
    running = [{**row, "marketState": "REGULAR"} for row in quotes(monday)]
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: running)
    assert market_service.get_popular_market("US", now=monday, require_close=True) is None
    assert len(market_service.get_popular_market("US", now=monday)["stocks"]) == 100


def test_other_requests_can_read_cached_ranking_during_refresh(monkeypatch):
    friday = datetime(2026, 6, 26, 20, 20, tzinfo=timezone.utc)
    monday = datetime(2026, 6, 29, 20, 20, tzinfo=timezone.utc)
    started = Event()
    release = Event()
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: quotes(friday))
    cached = market_service.get_popular_market("US", now=friday)

    def slow_provider(*args):
        started.set()
        assert release.wait(3)
        return quotes(monday)

    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", slow_provider)
    with ThreadPoolExecutor(max_workers=2) as executor:
        refresh = executor.submit(market_service.get_popular_market, "US", now=monday)
        try:
            assert started.wait(1)
            reader = executor.submit(market_service.get_popular_market, "US", now=monday)
            assert reader.result(timeout=1) is cached
        finally:
            release.set()
        assert refresh.result()["as_of"] == monday.isoformat()


def test_cold_concurrent_read_distinguishes_in_flight_refresh_from_failure(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    ranking = market_service.MarketRanking()
    monkeypatch.setattr(market_service, "_rankings", {"US": ranking})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: [])
    with ranking.lock, pytest.raises(market_service.MarketRankingInProgress):
        market_service.get_popular_market("US", now=now)
    assert market_service.get_popular_market("US", now=now, require_close=True) is None
    reference = market_service.get_popular_market("US", now=now)
    assert reference["is_reference"] is True
    assert len(reference["stocks"]) == 100
    with ranking.lock, pytest.raises(market_service.MarketRankingInProgress):
        market_service.get_popular_market("US", now=now.replace(minute=22))


def test_reference_list_is_replaced_when_the_provider_recovers(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    older_close = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)
    mixed = quotes(older_close)
    mixed[-1]["regularMarketTime"] = int(now.replace(minute=0).timestamp())
    fetches = iter([[], quotes(older_close), mixed, quotes(now.replace(minute=0))])
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: next(fetches))

    reference = market_service.get_popular_market("US", now=now)
    assert reference["is_reference"] is True
    assert market_service.get_popular_market("US", now=now, require_close=True) is None
    assert market_service.get_popular_market("US", now=now.replace(minute=22)) is reference
    assert market_service.get_popular_market("US", now=now.replace(minute=24)) is reference
    latest = market_service.get_popular_market("US", now=now.replace(minute=26))
    assert not latest.get("is_reference")
    assert latest["as_of"] > reference["as_of"]


def test_reference_tickers_cannot_confirm_exchange_eligibility(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: [])
    monkeypatch.setattr(stock_service.market_data_provider, "get_ticker_metadata", lambda _: None)
    monkeypatch.setattr(stock_service, "get_stock_price", lambda _: 99.0)
    monkeypatch.setattr(stock_service, "_info_cache", {})

    reference = market_service.get_popular_market("US", now=now)
    ticker = next(row["ticker"] for row in reference["stocks"] if row["ticker"] not in stock_service.US_STOCK_NAMES_EN)
    assert stock_service.get_stock_info(ticker) is None


def test_current_intraday_quotes_replace_an_older_reference_without_confirming_the_close(monkeypatch):
    now = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
    quote_time = now + timedelta(seconds=1)
    running = [{**row, "marketState": "REGULAR"} for row in quotes(quote_time)]
    clock = iter([100.0, 102.0, 102.0])
    monkeypatch.setattr(market_service, "monotonic", lambda: next(clock))
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: running)

    assert market_service.get_popular_market("US", now=now, require_close=True) is None
    current = market_service.get_popular_market("US", now=now)
    assert not current.get("is_reference")
    assert current["as_of"] == quote_time.isoformat()


def test_chart_quotes_reprice_the_reference_when_the_screener_fails(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    close = datetime(2026, 12, 1, 21, 0, tzinfo=timezone.utc)
    reference = market_service.get_market_reference("US")["stocks"]
    requested = []

    def chart_quotes(symbols):
        requested.extend(symbols)
        return {
            row["ticker"]: {
                "price": row["price"] * 2, "previous_close": row["price"], "time": close.timestamp(),
                "trading": False, "exchange": "NMS", "quote_type": "EQUITY", "currency": "USD",
                "long_name": f"Issuer {row['ticker']}",
            }
            for row in reference
        }

    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: [])
    monkeypatch.setattr(market_service, "fetch_chart_quotes", chart_quotes)

    ranking = market_service.get_popular_market("US", now=now, require_close=True)
    assert not ranking.get("is_reference")
    assert requested == [row["ticker"] for row in reference]
    assert len(ranking["stocks"]) == 100
    first = ranking["stocks"][0]
    expected = next(row for row in reference if row["ticker"] == first["ticker"])
    assert first["name"] == expected["name"]
    assert first["price"] == round(expected["price"] * 2, 2)
    assert abs(first["market_cap"] - expected["market_cap"] * 2) <= 1
    assert first["change_pct"] == 100


def test_chart_fallback_keeps_the_reference_when_quotes_are_missing(monkeypatch):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=timezone.utc)
    reference = market_service.get_market_reference("US")["stocks"]
    monkeypatch.setattr(market_service, "_rankings", {"US": market_service.MarketRanking()})
    monkeypatch.setattr(market_service, "fetch_market_cap_quotes", lambda *_: [])
    monkeypatch.setattr(market_service, "fetch_chart_quotes", lambda symbols: {
        row["ticker"]: {
            "price": row["price"], "previous_close": None, "time": now.timestamp(), "trading": False,
            "exchange": "NMS", "quote_type": "EQUITY", "currency": "USD", "long_name": None,
        }
        for row in reference[:50]
    })

    assert market_service.get_popular_market("US", now=now)["is_reference"] is True
