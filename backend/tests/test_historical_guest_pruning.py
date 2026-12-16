"""Old guests that never played are removed; nobody's game ever is."""

from datetime import datetime, timedelta, timezone
from threading import Thread

from fastapi import HTTPException
from sqlalchemy import insert, select, text, update
from sqlalchemy.orm import Session

from app.database import Base
from app.historical_session_models import historical_guests as guests
from app.models import User
from app.services import historical_gameplay
from app.services.historical_gameplay import GUEST_UNUSED_FOR, lock_owner, prune_unused_guests
from app.services.historical_session_service import HistoricalOwner, guest_credential_digest
from tests.test_historical_game_sessions import migration
from tests.test_historical_gameplay import API, gameplay, setup_body  # noqa: F401
from tests.test_history_api import pinned  # noqa: F401
from tests.test_history_ingestion import _migrate
from tests.test_history_storage import pg_schema  # noqa: F401

OLD = datetime.now(timezone.utc) - GUEST_UNUSED_FOR - timedelta(days=1)


def new_guest(client):
    credential = client.post(f"{API}/guest").json()["credential"]
    return credential, {"X-Historical-Guest": credential}


def age(db, credential):
    db.execute(update(guests).where(
        guests.c.credential_digest == guest_credential_digest(credential)).values(created_at=OLD))
    db.commit()


def known(db, credential):
    return db.execute(select(guests.c.id).where(
        guests.c.credential_digest == guest_credential_digest(credential))).scalar_one_or_none() is not None


def test_only_an_old_unclaimed_guest_without_games_is_removed(gameplay, db_session):  # noqa: F811
    unused, _ = new_guest(gameplay)
    recent, _ = new_guest(gameplay)
    player, headers = new_guest(gameplay)
    game = gameplay.post(API, json=setup_body(), headers=headers).json()
    claimed, _ = new_guest(gameplay)
    user = db_session.execute(select(User.id)).scalars().first()
    if user is None:
        user = db_session.execute(insert(User.__table__).values(username="claimer").returning(User.id)).scalar_one()
    db_session.execute(update(guests).where(
        guests.c.credential_digest == guest_credential_digest(claimed)).values(claimed_user_id=user))
    db_session.commit()
    for credential in (unused, player, claimed):
        age(db_session, credential)

    new_guest(gameplay)

    assert not known(db_session, unused)
    assert known(db_session, recent) and known(db_session, player) and known(db_session, claimed)
    assert gameplay.get(f"{API}/{game['id']}", headers=headers).status_code == 200


def test_one_request_removes_a_bounded_number(gameplay, db_session, monkeypatch):  # noqa: F811
    monkeypatch.setattr(historical_gameplay, "GUEST_PRUNE_BATCH", 2)
    old = [new_guest(gameplay)[0] for _ in range(3)]
    for credential in old:
        age(db_session, credential)
    prune_unused_guests(db_session)
    db_session.commit()
    assert [known(db_session, credential) for credential in old] == [False, False, True]


def test_a_removed_guest_is_told_its_credential_is_unknown(gameplay, db_session):  # noqa: F811
    credential, headers = new_guest(gameplay)
    age(db_session, credential)
    new_guest(gameplay)
    response = gameplay.get(API, headers=headers)
    # The browser matches this exact text to ask for a new guest.
    assert (response.status_code, response.json()["detail"]) == (401, "Invalid guest credential")


def old_postgres_guest(pg_schema):  # noqa: F811
    engine, _, roles = pg_schema
    Base.metadata.create_all(engine)
    _migrate(engine)
    with engine.begin() as conn:
        migration.migrate(conn, True, roles=roles)
        return engine, conn.execute(insert(guests).values(
            credential_digest="a" * 64, created_at=OLD).returning(guests.c.id)).scalar_one()


def test_postgres_a_guest_starting_a_game_is_skipped_without_waiting(pg_schema):  # noqa: F811
    engine, guest_id = old_postgres_guest(pg_schema)
    with Session(engine) as player, Session(engine) as pruner:
        lock_owner(player, HistoricalOwner(guest_id=guest_id))
        pruner.execute(text("SET LOCAL lock_timeout = '500ms'"))
        prune_unused_guests(pruner)
        pruner.commit()
        assert player.execute(select(guests.c.id)).scalars().all() == [guest_id]


def test_postgres_a_game_started_during_the_prune_is_refused_not_lost(pg_schema):  # noqa: F811
    engine, guest_id = old_postgres_guest(pg_schema)
    outcome = []

    def start():
        with Session(engine) as player:
            player.execute(text("SET LOCAL lock_timeout = '5s'"))
            try:
                lock_owner(player, HistoricalOwner(guest_id=guest_id))
                outcome.append("locked")
            except HTTPException as error:
                outcome.append(error.status_code)

    with Session(engine) as pruner:
        prune_unused_guests(pruner)
        player = Thread(target=start)
        player.start()
        player.join(0.5)
        assert player.is_alive() and outcome == []
        pruner.commit()
    player.join(10)
    assert outcome == [401]
