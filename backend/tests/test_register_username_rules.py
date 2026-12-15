"""New usernames cannot imitate another name with invisible characters or spacing."""

import pytest

from app.services.auth_rate_limit import auth_rate_limiter

PASSWORD = "passw0rd1"


def register(client, username):
    auth_rate_limiter.reset()
    return client.post("/auth/register", json={"username": username, "password": PASSWORD})


@pytest.mark.parametrize("username", [
    " demo", "demo ", "\tdemo", "alice ", "　alice",   # surrounding whitespace
    "de​mo", "ali‍ce", "﻿alice",              # zero-width
    "‮ecila", "ali⁦ce",                            # direction overrides
    "bob\n", "ali\x00ce", "ali\x7fce", "ali ce",        # control and line separators
])
def test_invisible_or_padded_usernames_are_rejected(client, username):
    response = register(client, username)
    assert response.status_code == 422
    assert username not in response.text


@pytest.mark.parametrize("username", ["Demo", "DEMO", "ｄｅｍｏ", "ＤＥＭＯ"])
def test_the_reserved_demo_name_is_matched_after_folding(client, username):
    assert register(client, username).status_code == 409


@pytest.mark.parametrize("username", ["alice", "Alice Kim", "주식왕", "josé_92", "a.b-c", "demo2"])
def test_ordinary_usernames_still_register(client, username):
    response = register(client, username)
    assert response.status_code == 201
    assert response.json()["username"] == username


def test_login_refuses_a_nul_byte_without_querying(client):
    response = client.post("/auth/login", json={"username": "ali\x00ce", "password": PASSWORD})
    assert response.status_code == 422


def test_an_existing_account_with_an_old_style_name_can_still_sign_in(client, db_session, test_password_hash):
    """The rule applies at registration; it must not lock anyone out."""
    from app.models import User

    db_session.add(User(username=" padded", hashed_password=test_password_hash))
    db_session.commit()
    response = client.post("/auth/login", json={"username": " padded", "password": "testpass123"})
    assert response.status_code == 200
