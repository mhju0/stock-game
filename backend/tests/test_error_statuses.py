"""A failed read answers with an error status, never a 200 carrying an error field."""

import pytest


@pytest.mark.parametrize("path,patched,status,detail", [
    ("/stock/ZZZZ", "app.routes.stocks.get_stock_info", 404, "Stock not found"),
    ("/market/top30/JP", None, 404, "Market must be US or KR"),
    ("/game/benchmark/SP500", "app.routes.game.get_benchmark_data", 503, "Benchmark data unavailable"),
    ("/game/benchmark/NIKKEI", None, 404, "Unknown benchmark index"),
])
def test_failed_reads_have_an_error_status(client, monkeypatch, path, patched, status, detail):
    if patched:
        monkeypatch.setattr(patched, lambda *args: None)
    response = client.get(path)
    # The frontend translates the first and third of these by their exact text.
    assert (response.status_code, response.json()) == (status, {"detail": detail})


def test_a_benchmark_index_is_accepted_in_any_case(client, monkeypatch):
    rows = [{"date": "2026-12-01", "close": 1.0, "change_pct": 0.0}]
    monkeypatch.setattr("app.routes.game.get_benchmark_data", lambda *args: rows)
    assert client.get("/game/benchmark/sp500").json() == rows
