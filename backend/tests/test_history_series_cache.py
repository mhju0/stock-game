"""Chart and benchmark series are cached briefly; empty or failed fetches are not."""

import pandas as pd
import pytest

from app.services import market_data_provider


class FakeTicker:
    calls = 0
    frame = None

    def __init__(self, symbol):
        self.symbol = symbol

    def history(self, **_kwargs):
        type(self).calls += 1
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame


def series(rows=3):
    index = pd.date_range("2026-11-02", periods=rows, freq="B")
    return pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 1000}, index=index)


@pytest.fixture
def provider(monkeypatch):
    FakeTicker.calls = 0
    FakeTicker.frame = series()
    monkeypatch.setattr(market_data_provider.yf, "Ticker", FakeTicker)
    return FakeTicker


def test_repeated_chart_requests_share_one_fetch(provider):
    first = market_data_provider.get_stock_history("AAPL", "1mo")
    second = market_data_provider.get_stock_history("AAPL", "1mo")
    assert provider.calls == 1
    assert first == second and len(first) == 3

    first[0]["close"] = -1
    first.clear()
    assert market_data_provider.get_stock_history("AAPL", "1mo") == second

    market_data_provider.get_stock_history("AAPL", "3mo")
    market_data_provider.get_stock_history("MSFT", "1mo")
    assert provider.calls == 3


def test_unknown_periods_share_the_default_series(provider):
    for period in ("", "bogus", "10y", "1mo"):
        assert len(market_data_provider.get_stock_history("AAPL", period)) == 3
    assert provider.calls == 1


def test_repeated_benchmark_reads_share_one_fetch(provider):
    first = market_data_provider.get_close_history("^GSPC", "2026-11-01")
    assert market_data_provider.get_close_history("^GSPC", "2026-11-01") == first
    assert provider.calls == 1
    market_data_provider.get_close_history("^GSPC", "2026-11-02")
    assert provider.calls == 2


def test_empty_and_failed_fetches_are_retried(provider):
    provider.frame = series(0)
    assert market_data_provider.get_stock_history("AAPL") == []
    provider.frame = RuntimeError("provider down")
    assert market_data_provider.get_stock_history("AAPL") == []
    provider.frame = series()
    assert len(market_data_provider.get_stock_history("AAPL")) == 3
    assert provider.calls == 3


def test_a_series_expires_and_the_cache_stays_small(provider, monkeypatch):
    market_data_provider.get_stock_history("AAPL")
    clock = market_data_provider.time.time()
    monkeypatch.setattr(market_data_provider.time, "time", lambda: clock + market_data_provider.HISTORY_CACHE_TTL + 1)
    market_data_provider.get_stock_history("AAPL")
    assert provider.calls == 2

    for number in range(market_data_provider.MAX_HISTORY_CACHE_KEYS + 10):
        market_data_provider.get_close_history(f"S{number}", "2026-11-01")
    assert len(market_data_provider._history_cache) == market_data_provider.MAX_HISTORY_CACHE_KEYS
