"""Starting the API must not download market data nobody asked for."""

import threading
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import market_service


def test_startup_issues_no_market_download():
    before = set(threading.enumerate())
    with patch("app.main.load_market_anchor"), patch("app.main.seed_demo"), \
            patch("app.services.market_data_provider.fetch_market_closes", return_value={}) as download:
        with TestClient(app):
            pass
        # Wait for anything startup left running before the fake is removed.
        for thread in set(threading.enumerate()) - before:
            thread.join(timeout=15)
        assert download.call_count == 0


def test_top_30_still_loads_on_request():
    closes = {"NVDA": (110.0, 100.0)}
    with patch("app.services.market_data_provider.get_market_closes", return_value=closes) as lookup:
        rows = market_service.get_top_30("US")
    assert lookup.call_count == 1
    assert [row["ticker"] for row in rows] == ["NVDA"]
    assert rows[0]["change_pct"] == 10.0
