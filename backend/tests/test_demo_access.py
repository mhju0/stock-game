from app.auth import create_access_token
from app.models import GameSession, User
from app.services.seed_service import DEMO_PASSWORD, seed_demo


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def test_public_demo_can_sign_in_and_read_but_all_mutations_fail(client, db_session, monkeypatch):
    monkeypatch.setenv("ENABLE_DEV_TOOLS", "true")
    seed_demo(db_session)
    demo = db_session.query(User).filter_by(username="demo").one()
    session = db_session.query(GameSession).filter_by(user_id=demo.id, status="active").first()
    login = client.post("/auth/login", json={"username": "demo", "password": DEMO_PASSWORD})
    assert login.status_code == 200
    headers = auth_header(login.json()["access_token"])
    assert client.get("/game/sessions", headers=headers).status_code == 200

    order = {"ticker": "AAPL", "quantity": 1}
    exchange = {"from_currency": "KRW", "amount": 1000}
    create = {"title": "New demo game", "duration_days": 30, "starting_balance_krw": 1000000}
    for method, path, payload in (
        ("POST", "/game/sessions", create),
        ("POST", "/game/new", create),
        ("PATCH", f"/game/sessions/{session.id}", {"title": "Changed"}),
        ("DELETE", f"/game/sessions/{session.id}", None),
        ("POST", "/trade/buy", order),
        ("POST", "/trade/sell", order),
        ("POST", "/trade/exchange", exchange),
        ("POST", f"/game/sessions/{session.id}/trade/buy", order),
        ("POST", f"/game/sessions/{session.id}/trade/sell", order),
        ("POST", f"/game/sessions/{session.id}/trade/exchange", exchange),
        ("POST", "/watchlist/add?ticker=AAPL", None),
        ("DELETE", "/watchlist/remove/LLY", None),
        ("POST", "/admin/add-funds", {"currency": "KRW", "amount": 1000}),
        ("POST", "/admin/remove-funds", {"currency": "KRW", "amount": 1000}),
        ("DELETE", f"/users/{demo.id}", None),
    ):
        response = client.request(method, path, headers=headers, json=payload)
        assert response.status_code == 403, (method, path, response.json())
        assert response.json()["detail"] == "Demo account is read-only"


def test_only_configured_owner_can_manage_the_demo(client, db_session, monkeypatch):
    seed_demo(db_session)
    demo = db_session.query(User).filter_by(username="demo").one()
    session = db_session.query(GameSession).filter_by(user_id=demo.id, status="active").first()
    owner = {"username": "demo-maintenance-test", "password": "testpassword1"}
    visitor = {"username": "demo-visitor-test", "password": "testpassword2"}
    owner_id = client.post("/auth/register", json=owner).json()["user_id"]
    assert client.post("/auth/register", json=visitor).status_code == 201
    assert client.post("/auth/login", json={**owner, "manage_demo": True}).status_code == 401
    monkeypatch.setenv("DEMO_OWNER_USER_ID", str(owner_id))
    monkeypatch.setenv("DEMO_OWNER_USERNAME", owner["username"])

    for credentials in (visitor, {"username": "demo", "password": DEMO_PASSWORD}):
        assert client.post("/auth/login", json={**credentials, "manage_demo": True}).status_code == 401

    personal_token = create_access_token(owner_id, owner["username"])
    path = f"/game/sessions/{session.id}"
    assert client.patch(path, headers=auth_header(personal_token), json={"title": "New demo title"}).status_code == 404
    login = client.post("/auth/login", json={**owner, "manage_demo": True})
    assert login.status_code == 200
    headers = auth_header(login.json()["access_token"])
    assert client.patch(path, headers=headers, json={"title": "New demo title"}).status_code == 200
    assert seed_demo(db_session, reset_existing=False) is False
    assert client.delete(f"/users/{demo.id}", headers=headers).status_code == 403
    assert client.delete(f"/users/{owner_id}", headers=auth_header(personal_token)).status_code == 403

    monkeypatch.delenv("DEMO_OWNER_USER_ID")
    assert client.patch(path, headers=headers, json={"title": "Revoked edit"}).status_code == 403
    assert client.get(path, headers=headers).json()["session"]["title"] == "New demo title"
