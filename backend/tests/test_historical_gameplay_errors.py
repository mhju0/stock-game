"""Rejected historical gameplay requests: status codes, messages, and untouched game state."""

from app.auth import create_access_token
from app.models import User
from tests.test_historical_gameplay import API, gameplay, send, setup_body  # noqa: F401
from tests.test_history_api import GUEST, bearer, pinned  # noqa: F401

SERVICE = "app.services.historical_gameplay"


def start(client, auth=None, **changes):
    response = client.post(API, json=setup_body(**changes), headers=auth or bearer())
    assert response.status_code == 201, response.json()
    return response.json()


def read(client, game_id, auth=None):
    response = client.get(f"{API}/{game_id}", headers=auth or bearer())
    assert response.status_code == 200
    return response.json()


def assert_rejected(response, status, message):
    assert response.status_code == status, response.json()
    assert response.json()["detail"] == message


def assert_unchanged(client, game, auth=None):
    now = read(client, game["id"], auth)
    assert now["version"] == game["version"]
    assert now["cash"] == game["cash"]


def test_buy_beyond_cash_is_rejected_without_changing_the_game(gameplay):
    game = start(gameplay, starting_cash=1_000_000)
    order = {"kind": "buy", "symbol": "000001", "quantity": 1_000_000, "version": game["version"]}
    response = send(gameplay, game["id"], "too-big-buy", order, bearer())
    assert_rejected(response, 409, "Insufficient cash")
    assert_unchanged(gameplay, game)
    assert read(gameplay, game["id"])["trades"] == []


def test_sell_without_holding_is_rejected_without_changing_the_game(gameplay):
    game = start(gameplay)
    order = {"kind": "sell", "symbol": "000001", "quantity": 1, "version": game["version"]}
    assert_rejected(send(gameplay, game["id"], "sell-nothing", order, bearer()), 409, "Insufficient shares")
    assert_unchanged(gameplay, game)


def test_sell_more_than_held_is_rejected_and_keeps_the_position(gameplay):
    auth = bearer()
    game = start(gameplay)
    buy = {"kind": "buy", "symbol": "000001", "quantity": 2, "version": game["version"]}
    bought = send(gameplay, game["id"], "buy-two-shares", buy, auth)
    assert bought.status_code == 200, bought.json()
    sell = {"kind": "sell", "symbol": "000001", "quantity": 3, "version": bought.json()["version"]}
    assert_rejected(send(gameplay, game["id"], "sell-three-shares", sell, auth), 409, "Insufficient shares")
    assert_unchanged(gameplay, bought.json())
    assert float(read(gameplay, game["id"])["holdings"][0]["quantity"]) == 2


def test_game_cap_blocks_another_game_until_one_is_deleted(gameplay, monkeypatch):
    monkeypatch.setattr(f"{SERVICE}.MAX_GAMES", 1)
    auth = bearer(12)
    first = start(gameplay, auth)
    blocked = gameplay.post(API, json=setup_body(), headers=auth)
    assert_rejected(blocked, 409, "Delete an existing game before starting another")
    assert len(gameplay.get(API, headers=auth).json()["games"]) == 1
    assert gameplay.delete(f"{API}/{first['id']}", headers=auth).status_code == 204
    assert gameplay.post(API, json=setup_body(), headers=auth).status_code == 201


def test_command_limit_blocks_commands_but_not_finishing(gameplay, monkeypatch):
    monkeypatch.setattr(f"{SERVICE}.MAX_COMMANDS", 1)
    auth = bearer()
    game = start(gameplay)
    first = send(gameplay, game["id"], "advance-one", {"kind": "advance", "step": "day", "version": 1}, auth)
    assert first.status_code == 200, first.json()
    second = {"kind": "advance", "step": "day", "version": first.json()["version"]}
    assert_rejected(send(gameplay, game["id"], "advance-two", second, auth), 409,
                    "Command limit reached. Finish the run to save a result")
    assert_unchanged(gameplay, first.json())
    finish = {"kind": "finish", "confirm": True, "version": first.json()["version"]}
    assert send(gameplay, game["id"], "finish-run", finish, auth).status_code == 200


def test_starting_cash_below_supported_range_is_rejected(gameplay):
    response = gameplay.post(API, json=setup_body(starting_cash=1_000), headers=bearer(12))
    assert_rejected(response, 422, "Starting cash is outside the supported range")
    assert gameplay.get(API, headers=bearer(12)).json()["games"] == []


def test_unknown_window_is_not_found(gameplay):
    response = gameplay.post(API, json=setup_body(window_id=999), headers=bearer(12))
    assert_rejected(response, 404, "Playable window not found")
    assert gameplay.get(API, headers=bearer(12)).json()["games"] == []


def test_archive_before_finish_is_rejected_without_changing_the_game(gameplay):
    game = start(gameplay)
    archive = {"kind": "archive", "version": game["version"]}
    assert_rejected(send(gameplay, game["id"], "archive-early", archive, bearer()), 409,
                    "Finish the game before archiving it")
    assert_unchanged(gameplay, game)
    assert read(gameplay, game["id"])["status"] == "active"


def test_account_and_guest_credentials_together_are_rejected(gameplay):
    headers = {**bearer(), "X-Historical-Guest": GUEST}
    response = gameplay.get(API, headers=headers)
    assert_rejected(response, 400, "Choose one historical identity")
    posted = gameplay.post(API, json=setup_body(), headers=headers)
    assert_rejected(posted, 400, "Choose one historical identity")
    assert len(gameplay.get(API, headers=bearer()).json()["games"]) == 2


def test_demo_account_cannot_claim_guest_games(gameplay, db_session, monkeypatch):
    monkeypatch.setenv("DEMO_OWNER_USER_ID", "11")
    monkeypatch.setenv("DEMO_OWNER_USERNAME", "history-owner")
    db_session.add(User(id=13, username="demo"))
    db_session.commit()
    token = create_access_token(13, "demo", demo_owner_id=11)
    guest = gameplay.post(f"{API}/guest").json()["credential"]
    response = gameplay.post(f"{API}/claim", headers={
        "Authorization": f"Bearer {token}", "X-Historical-Guest": guest,
    })
    assert_rejected(response, 403, "The demo account cannot claim guest games")
    # The guest save is still usable by its guest credential, i.e. nothing was transferred.
    assert gameplay.get(API, headers={"X-Historical-Guest": guest}).status_code == 200


def test_reusing_an_idempotency_key_for_another_command_is_rejected(gameplay):
    auth = bearer()
    game = start(gameplay)
    advance = {"kind": "advance", "step": "day", "version": 1}
    done = send(gameplay, game["id"], "shared-key", advance, auth)
    assert done.status_code == 200, done.json()
    other = {"kind": "advance", "step": "week", "version": 1}
    assert_rejected(send(gameplay, game["id"], "shared-key", other, auth), 409,
                    "Idempotency key reused for a different command")
    assert_unchanged(gameplay, done.json())
