"""Ownership primitives shared by the historical read and gameplay routes."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.historical_session_models import historical_game_sessions, historical_guests


@dataclass(frozen=True)
class HistoricalOwner:
    user_id: int | None = None
    guest_id: int | None = None

    def __post_init__(self) -> None:
        if (self.user_id is None) == (self.guest_id is None):
            raise ValueError("A historical owner has exactly one identity")

    def session_filter(self):
        if self.user_id is not None:
            return historical_game_sessions.c.user_id == self.user_id
        return historical_game_sessions.c.guest_id == self.guest_id


def guest_credential_digest(credential: str) -> str:
    return sha256(credential.encode("utf-8")).hexdigest()


def get_historical_guest(db: Session, credential: str, *, for_update: bool = False) -> Mapping:
    query = select(historical_guests).where(
        historical_guests.c.credential_digest == guest_credential_digest(credential)
    )
    if for_update:
        query = query.with_for_update()
    guest = db.execute(query).mappings().first()
    if guest is None:
        raise HTTPException(status_code=401, detail="Invalid guest credential")
    return guest


def get_owned_historical_session(
    db: Session, owner: HistoricalOwner, session_id: int, *, for_update: bool = False,
) -> Mapping:
    query = select(historical_game_sessions).where(
        historical_game_sessions.c.id == session_id, owner.session_filter()
    )
    if for_update:
        query = query.with_for_update()
    session = db.execute(query).mappings().first()
    if session is None:
        raise HTTPException(status_code=404, detail="Game session not found")
    return session
