"""Legacy current-session routes (/game/status, /game/summary, /game/history) and the historical window list."""

from datetime import datetime, timedelta, timezone

import pytest

from app.auth import create_access_token
from app.models import User
from tests.test_game import create_session, current_user
from tests.test_historical_gameplay import API, gameplay  # noqa: F401
from tests.test_history_api import pinned  # noqa: F401

PAST = datetime.now(timezone.utc) - timedelta(days=1)


def other_user(db_session):
    user = User(username="other-player")
    db_session.add(user)
    db_session.flush()
    return user


@pytest.mark.parametrize("path", ["/game/status", "/game/summary", "/game/history"])
def test_legacy_game_routes_require_a_bearer_token(client, path):
    assert client.get(path).status_code in (401, 403)
    bad = client.get(path, headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401


@pytest.mark.parametrize("path", ["/game/status", "/game/summary"])
def test_user_without_a_session_is_inactive(client, auth_headers, path):
    response = client.get(path, headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {"active": False}


def test_history_is_empty_for_a_user_without_sessions(client, auth_headers):
    response = client.get("/game/history", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_status_reflects_the_active_session(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user, title="Live run", cash_krw=750_000,
                             starting_balance_krw=1_000_000)
    db_session.commit()
    data = client.get("/game/status", headers=auth_headers).json()
    assert data["active"] is True
    assert data["session_id"] == session.id
    assert data["title"] == "Live run"
    assert data["status"] == "active"
    assert data["is_expired"] is False
    assert data["starting_balance_krw"] == 1_000_000
    assert data["cash_krw"] == 750_000
    assert data["duration_days"] == 90
    assert 0 < data["days_remaining"] <= 90


def test_summary_reflects_the_active_session_without_trades(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user, title="Live run", cash_krw=1_000_000)
    db_session.commit()
    data = client.get("/game/summary", headers=auth_headers).json()
    assert data["active"] is True
    assert data["session_id"] == session.id
    assert data["title"] == "Live run"
    assert data["total_trades"] == 0
    assert data["current_holdings_count"] == 0
    assert data["most_traded"] is None
    assert data["current_value_krw"] == 1_000_000
    assert data["total_return"] == 0


def test_status_and_summary_pick_the_newest_active_session(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    create_session(db_session, user, title="Older", start_offset_days=-5)
    newer = create_session(db_session, user, title="Newer", start_offset_days=-1)
    db_session.commit()
    for path in ("/game/status", "/game/summary"):
        data = client.get(path, headers=auth_headers).json()
        assert data["session_id"] == newer.id
        assert data["title"] == "Newer"


def test_status_ignores_another_users_active_session(client, db_session, auth_headers):
    create_session(db_session, other_user(db_session), title="Not mine")
    db_session.commit()
    assert client.get("/game/status", headers=auth_headers).json() == {"active": False}
    assert client.get("/game/summary", headers=auth_headers).json() == {"active": False}


def test_ended_sessions_are_not_current(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    create_session(db_session, user, title="Done", status="completed", is_active=False)
    create_session(db_session, user, title="Ran out", start_offset_days=-100, end_date=PAST)
    db_session.commit()
    assert client.get("/game/status", headers=auth_headers).json() == {"active": False}
    assert client.get("/game/summary", headers=auth_headers).json() == {"active": False}


def test_history_lists_only_ended_sessions_newest_first(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    create_session(db_session, user, title="Still running", start_offset_days=-1)
    create_session(db_session, user, title="Done old", status="completed", is_active=False,
                   start_offset_days=-30)
    create_session(db_session, user, title="Done new", status="completed", is_active=False,
                   start_offset_days=-10)
    create_session(db_session, user, title="Ran out", start_offset_days=-100, end_date=PAST)
    db_session.commit()
    data = client.get("/game/history", headers=auth_headers).json()
    assert [item["title"] for item in data] == ["Done new", "Done old", "Ran out"]
    assert [item["status"] for item in data] == ["completed", "completed", "expired"]
    assert {"id", "starting_balance_krw", "cash_krw", "final_value_krw", "final_return_pct",
            "duration_days", "start_date", "end_date"} <= set(data[0])


def test_history_never_shows_another_users_sessions(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    stranger = other_user(db_session)
    create_session(db_session, user, title="Mine", status="completed", is_active=False)
    create_session(db_session, stranger, title="Theirs", status="completed", is_active=False)
    db_session.commit()
    mine = client.get("/game/history", headers=auth_headers).json()
    assert [item["title"] for item in mine] == ["Mine"]
    theirs = client.get("/game/history", headers={
        "Authorization": f"Bearer {create_access_token(stranger.id, stranger.username)}",
    }).json()
    assert [item["title"] for item in theirs] == ["Theirs"]


@pytest.fixture
def four_ended_sessions(db_session, registered_user):
    user = current_user(db_session, registered_user)
    for index, title in enumerate(("A", "B", "C", "D"), start=1):
        create_session(db_session, user, title=title, status="completed", is_active=False,
                       start_offset_days=-10 * index)
    db_session.commit()


def titles(client, auth_headers, query):
    response = client.get(f"/game/history{query}", headers=auth_headers)
    assert response.status_code == 200
    return [item["title"] for item in response.json()]


def test_history_pagination_limit_and_offset(client, auth_headers, four_ended_sessions):
    assert titles(client, auth_headers, "") == ["A", "B", "C", "D"]
    assert titles(client, auth_headers, "?limit=2") == ["A", "B"]
    assert titles(client, auth_headers, "?limit=2&offset=2") == ["C", "D"]
    assert titles(client, auth_headers, "?limit=2&offset=1") == ["B", "C"]
    assert titles(client, auth_headers, "?offset=3") == ["D"]
    assert titles(client, auth_headers, "?offset=4") == []
    assert titles(client, auth_headers, "?limit=10&offset=100") == []


def test_history_pagination_clamps_out_of_range_values(client, auth_headers, four_ended_sessions):
    assert titles(client, auth_headers, "?offset=-5") == ["A", "B", "C", "D"]
    assert titles(client, auth_headers, "?limit=0") == ["A"]
    assert titles(client, auth_headers, "?limit=-3") == ["A"]
    assert titles(client, auth_headers, "?limit=100000") == ["A", "B", "C", "D"]


def test_history_rejects_non_integer_pagination(client, auth_headers):
    assert client.get("/game/history?limit=many", headers=auth_headers).status_code == 422
    assert client.get("/game/history?offset=1.5", headers=auth_headers).status_code == 422


def test_windows_are_empty_when_the_historical_schema_is_absent(client):
    response = client.get(f"{API}/windows")
    assert response.status_code == 200
    assert response.json() == {"windows": []}
    assert response.headers["cache-control"] == "private, no-store"


def test_windows_list_the_promoted_window_without_authentication(gameplay):
    response = gameplay.get(f"{API}/windows")
    assert response.status_code == 200
    windows = response.json()["windows"]
    assert len(windows) == 1
    assert set(windows[0]) == {"id", "market", "currency", "start_date", "end_date"}
    assert windows[0]["id"] == 1
    assert windows[0]["currency"] == "KRW"
    assert windows[0]["start_date"] < windows[0]["end_date"]
