"""Values the database driver would refuse are rejected as 422, not left to become a 500."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.test_game import create_session, current_user
from tests.test_historical_gameplay import API, gameplay, send, setup_body  # noqa: F401
from tests.test_history_api import bearer, pinned  # noqa: F401
from tests.test_security_headers import EXPECTED_HEADERS

HUGE = 10**30
PAST_INT4 = 2**31


@pytest.mark.parametrize("session_id", [HUGE, PAST_INT4, 0, -1])
@pytest.mark.parametrize("path", [
    "/game/sessions/{id}",
    "/game/sessions/{id}/status",
    "/game/sessions/{id}/summary",
    "/game/sessions/{id}/result",
    "/game/sessions/{id}/portfolio/account",
    "/game/sessions/{id}/portfolio/holdings",
    "/game/sessions/{id}/portfolio/transactions",
    "/game/sessions/{id}/portfolio/snapshots",
    "/game/sessions/{id}/analytics/performance",
    "/game/sessions/{id}/analytics/by-stock",
    "/game/sessions/{id}/analytics/by-sector",
    "/game/sessions/{id}/analytics/realized",
])
def test_session_ids_outside_the_column_range_are_rejected(client, auth_headers, path, session_id):
    response = client.get(path.format(id=session_id), headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.parametrize("action,body", [
    ("buy", {"ticker": "AAPL", "quantity": 1}),
    ("sell", {"ticker": "AAPL", "quantity": 1}),
    ("exchange", {"from_currency": "KRW", "to_currency": "USD", "amount": 1000}),
])
def test_session_trades_reject_ids_outside_the_column_range(client, auth_headers, action, body):
    response = client.post(f"/game/sessions/{HUGE}/trade/{action}", json=body, headers=auth_headers)
    assert response.status_code == 422


def test_session_writes_reject_ids_outside_the_column_range(client, auth_headers):
    assert client.patch(f"/game/sessions/{HUGE}", json={"title": "x"}, headers=auth_headers).status_code == 422
    assert client.delete(f"/game/sessions/{HUGE}", headers=auth_headers).status_code == 422


def test_an_unknown_session_in_range_is_still_not_found(client, auth_headers):
    assert client.get(f"/game/sessions/{PAST_INT4 - 1}", headers=auth_headers).status_code == 404


@pytest.mark.parametrize("path", [
    "/portfolio/transactions",
    "/portfolio/snapshots",
    "/game/history",
    "/game/sessions/{id}/portfolio/transactions",
    "/game/sessions/{id}/portfolio/snapshots",
])
def test_offsets_past_the_database_range_are_rejected(client, auth_headers, registered_user, db_session, path):
    session = create_session(db_session, current_user(db_session, registered_user))
    db_session.commit()
    url = path.format(id=session.id)

    assert client.get(f"{url}?offset={HUGE}", headers=auth_headers).status_code == 422
    assert client.get(f"{url}?offset={PAST_INT4}", headers=auth_headers).status_code == 422
    assert client.get(f"{url}?offset={PAST_INT4 - 1}", headers=auth_headers).status_code == 200
    assert client.get(f"{url}?offset=-5", headers=auth_headers).status_code == 200


def test_session_titles_cannot_carry_a_nul_byte(client, auth_headers, registered_user, db_session):
    session = create_session(db_session, current_user(db_session, registered_user))
    db_session.commit()

    assert client.post("/game/sessions", json={"title": "a\x00b"}, headers=auth_headers).status_code == 422
    assert client.patch(
        f"/game/sessions/{session.id}", json={"title": "a\x00b"}, headers=auth_headers,
    ).status_code == 422
    assert client.patch(
        f"/game/sessions/{session.id}", json={"title": "Línea 1\n한글 제목"}, headers=auth_headers,
    ).status_code == 200


def test_historical_inputs_are_bounded(gameplay):
    client, headers = gameplay, bearer()
    assert client.get(f"{API}/{HUGE}", headers=headers).status_code == 422
    assert client.delete(f"{API}/{HUGE}", headers=headers).status_code == 422
    assert client.get(f"/history/universe?session_id={HUGE}", headers=headers).status_code == 422
    assert client.post(API, json={**setup_body(), "title": "a\x00b"}, headers=headers).status_code == 422
    assert client.post(API, json={**setup_body(), "window_id": HUGE}, headers=headers).status_code == 422
    game_id = client.post(API, json=setup_body(), headers=headers).json()["id"]
    for command in (
        {"kind": "buy", "symbol": "0000\x0001", "quantity": 1, "version": 1},
        {"kind": "buy", "symbol": "000001", "quantity": 1, "version": HUGE},
    ):
        assert send(client, game_id, "key-bounds-1", command, headers).status_code == 422
    assert client.get(f"{API}/{game_id}", headers=headers).json()["version"] == 1


def test_an_unhandled_error_still_carries_the_security_headers():
    def broken():
        raise RuntimeError("boom")

    app.add_api_route("/__test_unhandled_error", broken)
    try:
        response = TestClient(app, raise_server_exceptions=False).get("/__test_unhandled_error")
    finally:
        app.router.routes[:] = [
            route for route in app.router.routes if getattr(route, "path", None) != "/__test_unhandled_error"
        ]
        app.middleware_stack = None

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    for header, value in EXPECTED_HEADERS.items():
        assert response.headers[header] == value
