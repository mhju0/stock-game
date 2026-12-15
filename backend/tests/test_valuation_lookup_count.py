"""
Portfolio reads fetch prices once per ticker.

Holdings, analytics by-stock/by-sector and the session summary call
get_prices_for_tickers and then get_infos_for_tickers. The info lookup only
supplies sector/industry there, so it must not repeat the price lookup: when a
cached price is stale and Yahoo is failing, every repeated lookup is another
upstream call that cannot succeed. These tests drive the real provider seam.
"""

import threading

import pandas as pd
import pytest

from app.services import market_data_provider, stock_service, valuation_service

TICKERS = ["AAPL", "MSFT", "005930.KS"]


class _CountingTicker:
    calls = {"history": 0, "info": 0}
    failing = False
    # Cold tickers are fetched from worker threads, so count under a lock.
    lock = threading.Lock()

    def __init__(self, ticker):
        self.ticker = ticker

    def history(self, period="1d", **_kwargs):
        with self.lock:
            type(self).calls["history"] += 1
        if type(self).failing:
            raise RuntimeError("upstream unavailable")
        return pd.DataFrame({"Close": [101.5]})

    @property
    def info(self):
        with self.lock:
            type(self).calls["info"] += 1
        if type(self).failing:
            raise RuntimeError("upstream unavailable")
        kr = self.ticker.endswith(".KS")
        return {
            "shortName": self.ticker,
            "currency": "KRW" if kr else "USD",
            "exchange": "KSC" if kr else "NMS",
        }


def _clear_caches():
    market_data_provider._price_cache.clear()
    market_data_provider._metadata_cache.clear()
    stock_service._info_cache.clear()


def _age_caches():
    for cache in (market_data_provider._price_cache, market_data_provider._metadata_cache):
        for entry in cache.values():
            entry["ts"] -= 10**6
    for entry in stock_service._info_cache.values():
        entry["ts"] -= 10**6


@pytest.fixture
def counting_provider(monkeypatch):
    _clear_caches()
    _CountingTicker.calls = {"history": 0, "info": 0}
    _CountingTicker.failing = False
    monkeypatch.setattr(market_data_provider.yf, "Ticker", _CountingTicker)
    yield _CountingTicker
    _clear_caches()


def _prices_and_infos():
    return (
        valuation_service.get_prices_for_tickers(TICKERS),
        valuation_service.get_infos_for_tickers(TICKERS),
    )


def test_cold_lookup_fetches_each_price_once(counting_provider):
    prices, infos = _prices_and_infos()

    assert counting_provider.calls == {"history": len(TICKERS), "info": len(TICKERS)}
    assert prices == {ticker: 101.5 for ticker in TICKERS}
    assert all(infos[ticker]["ticker"] == ticker for ticker in TICKERS)


def test_stale_cache_during_outage_retries_each_price_once(counting_provider):
    warm_prices, warm_infos = _prices_and_infos()
    _age_caches()
    counting_provider.failing = True
    counting_provider.calls = {"history": 0, "info": 0}

    prices, infos = _prices_and_infos()

    assert counting_provider.calls["history"] == len(TICKERS)
    assert prices == dict.fromkeys(warm_prices)
    assert infos == warm_infos


def test_metadata_lookup_omits_only_the_price(counting_provider):
    with_price = stock_service.get_stock_info("AAPL")
    calls_after_first = dict(counting_provider.calls)
    without_price = stock_service.get_stock_info("AAPL", include_price=False)

    assert with_price["price"] == 101.5
    assert "price" not in without_price
    assert without_price == {k: v for k, v in with_price.items() if k != "price"}
    assert counting_provider.calls == calls_after_first


def test_default_info_lookup_still_includes_price_for_trading(counting_provider):
    info = stock_service.get_stock_info("MSFT")

    assert info["price"] == 101.5
    assert counting_provider.calls["history"] == 1
