"""yfinance and pandas must not slow the start, or stop it when they fail."""

import os
import subprocess
import sys
import time

import pytest

from app.services import market_data_provider


def test_starting_the_app_does_not_load_the_market_library():
    loaded = subprocess.run(
        [sys.executable, "-c", "import sys, app.main; print([m for m in ('yfinance', 'pandas', 'exchange_calendars') if m in sys.modules])"],
        env={**os.environ, "JWT_SECRET_KEY": "test-only-key-for-the-import-check", "DATABASE_URL": "sqlite:///:memory:"},
        capture_output=True, text=True, check=True,
    )
    assert loaded.stdout.strip() == "[]"


def test_a_library_that_cannot_load_reads_as_no_data(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "yfinance", None)  # makes the import raise
    monkeypatch.setattr(market_data_provider, "yf", market_data_provider._LazyYfinance())
    monkeypatch.setattr(market_data_provider, "_price_cache", {})
    monkeypatch.setattr(market_data_provider, "_exchange_rate_cache", {"value": None, "timestamp": 0})

    market_data_provider.preload_market_library()
    assert "could not be loaded" in caplog.text
    assert market_data_provider.get_stock_price("AAPL") is None
    with pytest.raises(market_data_provider.ExchangeRateUnavailable):
        market_data_provider.get_exchange_rate()
    assert market_data_provider.fetch_market_closes(["AAPL"]) == {}
    assert market_data_provider.fetch_market_cap_quotes("US", {"NMS"}) == []
    assert market_data_provider.fetch_chart_quotes(["AAPL"]) == {}
    deadline = time.monotonic() + 5
    assert market_data_provider.fetch_ticker_closes("AAPL", previous_through=None, deadline=deadline) is None
