"""Search text is forwarded to the provider, so its length is bounded first."""

from unittest.mock import patch

from app.schemas import MAX_SEARCH_QUERY_LENGTH


def test_an_oversized_search_never_reaches_the_provider(client):
    with patch("app.routes.stocks.search_stocks", return_value=[]) as search:
        too_long = client.get("/stock/search/" + "a" * (MAX_SEARCH_QUERY_LENGTH + 1))
        huge = client.get("/stock/search/" + "가" * 2000)
    assert too_long.status_code == 422
    assert huge.status_code == 422
    assert search.call_count == 0


def test_ordinary_searches_still_reach_the_provider(client):
    with patch("app.routes.stocks.search_stocks", return_value=[{"ticker": "005930.KS"}]) as search:
        korean = client.get("/stock/search/삼성전자")
        longest = client.get("/stock/search/" + "a" * MAX_SEARCH_QUERY_LENGTH)
    assert korean.status_code == 200 and korean.json() == [{"ticker": "005930.KS"}]
    assert longest.status_code == 200
    assert [call.args[0] for call in search.call_args_list] == ["삼성전자", "a" * MAX_SEARCH_QUERY_LENGTH]
