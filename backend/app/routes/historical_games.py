"""Historical gameplay API. Account and guest authentication are independent."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
import weakref

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import DEMO_USERNAME, get_current_user
from app.database import get_db
from app.historical_auth import get_historical_owner
from app.historical_ledger_models import historical_positions, ledger_metadata
from app.historical_session_models import historical_game_sessions
from app.models import User
from app.schemas import MAX_DB_INT, NO_NUL_PATTERN, SessionId
from app.services.auth_rate_limit import client_address
from app.services.historical_gameplay import (
    active_data, claim, create_game, delete_game, execute, make_guest, public_game, windows,
)
from app.services.historical_session_service import HistoricalOwner, get_owned_historical_session
from app.services.history_service import historical_market, historical_schema_available, schema_seen_once
from app.services.public_rate_limit import trade_rate_limiter

router = APIRouter(prefix="/historical-games", tags=["historical games"])
Db = Annotated[Session, Depends(get_db)]
Owner = Annotated[HistoricalOwner, Depends(get_historical_owner)]


class HistoricalGameCreate(BaseModel):
    window_id: int = Field(gt=0, le=MAX_DB_INT)
    title: str = Field(min_length=1, max_length=80, pattern=NO_NUL_PATTERN)
    starting_cash: Decimal = Field(gt=0, le=1_000_000_000, decimal_places=2)
    duration_days: int = Field(default=365, ge=2, le=3650)
    start_date: date | None = None
    random: bool = False
    blind: bool = False
    god_mode: bool = False
    daily: bool = False
    scenario_id: str | None = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")

    @model_validator(mode="after")
    def validate_options(self):
        if not self.title.strip():
            raise ValueError("Fund name is required")
        if self.blind and (not self.random or self.god_mode or self.daily):
            raise ValueError("Blind Mode requires a random game")
        if self.start_date is not None and (self.random or self.daily):
            raise ValueError("Select either a date or a random start")
        if self.scenario_id and self.scenario_id.startswith("daily-"):
            raise ValueError("Daily challenge IDs are assigned by the server")
        if self.daily and self.god_mode:
            raise ValueError("Daily challenge cannot start in God Mode")
        return self


class HistoricalVersion(BaseModel):
    version: int = Field(ge=1, le=MAX_DB_INT)


class HistoricalOrder(HistoricalVersion):
    kind: Literal["buy", "sell"]
    symbol: str = Field(min_length=1, max_length=20, pattern=NO_NUL_PATTERN)
    venue: str | None = Field(default=None, max_length=12, pattern=NO_NUL_PATTERN)
    quantity: int | None = Field(default=None, strict=True, ge=1, le=1_000_000)
    close_all: bool = False

    @model_validator(mode="after")
    def validate_order_size(self):
        if self.close_all and (self.kind != "sell" or self.quantity is not None):
            raise ValueError("Closing a position is a sell order without a quantity")
        if not self.close_all and self.quantity is None:
            raise ValueError("Share quantity is required")
        return self


class HistoricalAdvance(HistoricalVersion):
    kind: Literal["advance"]
    step: Literal["day", "week", "month", "end"]


class HistoricalGod(HistoricalVersion):
    kind: Literal["god"]
    enabled: bool


class HistoricalGodCash(HistoricalVersion):
    kind: Literal["god-cash"]
    cash: Decimal = Field(ge=0, le=1_000_000_000_000, decimal_places=2)


class HistoricalGodJump(HistoricalVersion):
    kind: Literal["god-jump"]
    date: date


class HistoricalFinish(HistoricalVersion):
    kind: Literal["finish"]
    confirm: Literal[True]


class HistoricalArchive(HistoricalVersion):
    kind: Literal["archive"]


HistoricalCommand = Annotated[
    HistoricalOrder | HistoricalAdvance | HistoricalGod | HistoricalGodCash | HistoricalGodJump
    | HistoricalFinish | HistoricalArchive,
    Field(discriminator="kind"),
]
GuestHeader = Annotated[str, Header(alias="X-Historical-Guest", min_length=32, max_length=128)]


def prevent_cache(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


_ledger_seen = weakref.WeakSet()


def gameplay_available(db):
    if not historical_schema_available(db):
        return False
    return schema_seen_once(db, _ledger_seen, lambda inspector: (
        all(inspector.has_table(name) for name in ledger_metadata.tables) and any(
            column["name"] == "share_ratio" for column in inspector.get_columns(historical_positions.name)
        )
    ))


def require_gameplay(db):
    if not gameplay_available(db):
        raise HTTPException(status_code=503, detail="Historical gameplay is not available")


def limit(request: Request, action: str, maximum: int, owner: HistoricalOwner | None = None):
    identity = client_address(request)
    if owner is not None:
        identity = f"account:{owner.user_id}" if owner.user_id is not None else f"guest:{owner.guest_id}"
    retry_after = trade_rate_limiter.hit(f"historical:{action}:{identity}", limit=maximum, window_seconds=60)
    if retry_after is not None:
        raise HTTPException(status_code=429, detail="Try again in a moment",
                            headers={"Retry-After": str(retry_after)})


@router.get("/windows", dependencies=[Depends(prevent_cache)])
def playable_windows(db: Db):
    return {"windows": windows(db) if gameplay_available(db) else []}


@router.post("/guest", status_code=201, dependencies=[Depends(prevent_cache)])
def new_guest(request: Request, db: Db):
    require_gameplay(db)
    limit(request, "guest", 6)
    if not windows(db):
        raise HTTPException(status_code=409, detail="No historical game windows are available")
    return {"credential": make_guest(db)}


@router.post("/claim", status_code=204, dependencies=[Depends(prevent_cache)])
def claim_guest(request: Request, db: Db, guest_credential: GuestHeader,
                user: Annotated[User, Depends(get_current_user)]):
    require_gameplay(db)
    if user.username == DEMO_USERNAME:
        raise HTTPException(status_code=403, detail="The demo account cannot claim guest games")
    limit(request, "claim", 8, HistoricalOwner(user_id=user.id))
    claim(db, user.id, guest_credential)


@router.get("", dependencies=[Depends(prevent_cache)])
def list_games(db: Db, owner: Owner):
    require_gameplay(db)
    games = db.execute(select(historical_game_sessions).where(owner.session_filter()).order_by(
        historical_game_sessions.c.created_at.desc(), historical_game_sessions.c.id.desc(),
    )).mappings().all()
    items = [public_game(game) for game in games]
    eligible = [item["result"]["stars"] for item in items
                if item["result"] is not None and item["result"]["stars"] is not None]
    return {"games": items, "records": {"scored_games": len(eligible), "stars": sum(eligible)}}


@router.post("", status_code=201, dependencies=[Depends(prevent_cache)])
def start_game(body: HistoricalGameCreate, request: Request, db: Db, owner: Owner):
    require_gameplay(db)
    limit(request, "start", 15, owner)
    game_id = create_game(db, owner, body)
    return public_game(get_owned_historical_session(db, owner, game_id))


@router.get("/{session_id}", dependencies=[Depends(prevent_cache)])
def detail(session_id: SessionId, db: Db, owner: Owner, request: Request):
    require_gameplay(db)
    limit(request, "read", 90, owner)
    for _ in range(2):
        game = get_owned_historical_session(db, owner, session_id)
        view = public_game(game)
        if game["status"] != "active":
            return view
        data = active_data(historical_market(db, game))
        current = get_owned_historical_session(db, owner, session_id)
        if current["version"] == game["version"]:
            return {**view, **data}
        db.rollback()
    raise HTTPException(status_code=409, detail="Game changed. Reload before retrying")


@router.post("/{session_id}/commands", dependencies=[Depends(prevent_cache)])
def command(
    session_id: SessionId, body: HistoricalCommand, request: Request, db: Db, owner: Owner,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=64,
                               pattern=r"^[a-zA-Z0-9._:-]+$")],
):
    require_gameplay(db)
    limit(request, "command", 60, owner)
    return public_game(execute(db, owner, session_id, body, key))


@router.delete("/{session_id}", status_code=204, dependencies=[Depends(prevent_cache)])
def remove(session_id: SessionId, request: Request, db: Db, owner: Owner):
    require_gameplay(db)
    limit(request, "delete", 12, owner)
    delete_game(db, owner, session_id)
