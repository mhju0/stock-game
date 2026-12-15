"""Uncached quotes are fetched a few at a time; cached ones stay on the request thread."""

import threading
import time

from app.services import valuation_service

TICKERS = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "JPM"]


class Probe:
    def __init__(self, delay=0.05):
        self.delay = delay
        self.lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0
        self.calls = []
        self.threads = set()

    def price(self, ticker):
        with self.lock:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self.calls.append(ticker)
            self.threads.add(threading.get_ident())
        time.sleep(self.delay)
        with self.lock:
            self.in_flight -= 1
        return float(len(ticker))


def use(monkeypatch, probe, *, cached):
    monkeypatch.setattr(valuation_service, "get_stock_price", probe.price)
    monkeypatch.setattr(valuation_service, "has_fresh_price", lambda ticker: ticker in cached)


def test_uncached_prices_are_fetched_concurrently_within_the_bound(monkeypatch):
    probe = Probe()
    use(monkeypatch, probe, cached=set())

    started = time.monotonic()
    prices = valuation_service.get_prices_for_tickers(TICKERS + ["AAPL"])
    elapsed = time.monotonic() - started

    assert list(prices) == TICKERS
    assert prices == {ticker: float(len(ticker)) for ticker in TICKERS}
    assert sorted(probe.calls) == sorted(TICKERS)
    assert 2 <= probe.peak <= valuation_service.QUOTE_LOOKUP_WORKERS
    assert elapsed < probe.delay * len(TICKERS)


def test_cached_prices_stay_on_the_calling_thread(monkeypatch):
    probe = Probe(delay=0)
    use(monkeypatch, probe, cached=set(TICKERS[1:]))

    valuation_service.get_prices_for_tickers(TICKERS)

    assert probe.threads == {threading.get_ident()}
    assert probe.peak == 1


def test_a_failed_lookup_still_reaches_the_caller(monkeypatch):
    def broken(ticker):
        raise RuntimeError(ticker)

    monkeypatch.setattr(valuation_service, "get_stock_price", broken)
    monkeypatch.setattr(valuation_service, "has_fresh_price", lambda ticker: False)

    try:
        valuation_service.get_prices_for_tickers(TICKERS)
    except RuntimeError as error:
        assert str(error) == TICKERS[0]
    else:
        raise AssertionError("the lookup error was swallowed")
