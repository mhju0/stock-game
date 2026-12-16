from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import GameSession, Holding, PortfolioSnapshot, Transaction, User
from app.schemas import GameSessionCreateRequest, GameSessionUpdateRequest, NewGameRequest, PageOffset, SessionId
from app.services.benchmark_service import BENCHMARK_SYMBOLS, get_benchmark_data
from app.services.game_session_service import (
    get_current_session,
    get_owned_session,
    lock_user_for_mutation,
    resolve_session_lifecycle_state,
)
from app.services.public_rate_limit import enforce_market_data_rate_limit, enforce_session_create_rate_limit
from app.services.session_report_service import (
    build_session_result,
    build_session_status,
    build_session_summary,
    create_session,
    serialize_sessions,
)

router = APIRouter(prefix="/game", tags=["game"])


@router.get("/sessions")
def game_sessions(
    include_all: bool = False,
    include_completed: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Backward compatibility: callers that omit both flags still receive only
    # playable sessions. The current frontend opts into full session history.
    sessions = (
        db.query(GameSession)
        .filter(GameSession.user_id == current_user.id)
        .order_by(GameSession.start_date.desc(), GameSession.id.desc())
        .all()
    )
    if not include_all and not include_completed:
        sessions = [
            session
            for session in sessions
            if resolve_session_lifecycle_state(session) == "active"
        ]
    return {"sessions": serialize_sessions(db, current_user, sessions)}


@router.post("/sessions", dependencies=[Depends(enforce_session_create_rate_limit)])
def create_game_session(
    request: GameSessionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = create_session(
        db,
        current_user,
        title=request.title,
        duration_days=request.duration_days,
        starting_balance_krw=request.starting_balance_krw,
        starting_balance_usd=request.starting_balance_usd,
    )
    return {"status": "success", "session": serialize_sessions(db, current_user, [session])[0]}


@router.get("/sessions/{session_id}")
def get_game_session(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    return {"session": serialize_sessions(db, current_user, [session])[0]}


@router.patch("/sessions/{session_id}")
def update_game_session(
    session_id: SessionId,
    request: GameSessionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user = lock_user_for_mutation(db, current_user.id)
    session = get_owned_session(db, current_user, session_id, for_update=True)
    updates = request.model_dump(exclude_unset=True)

    if "title" in updates:
        title = (request.title or "").strip()
        session.title = title[:80] or "Trading Simulation"

    if "status" in updates:
        status = (request.status or "").strip().lower()
        if status not in {"active", "completed", "archived"}:
            raise HTTPException(status_code=400, detail="Invalid game session status")
        if status == "active" and resolve_session_lifecycle_state(session) in {
            "completed",
            "archived",
        }:
            raise HTTPException(
                status_code=400,
                detail="Ended game sessions cannot be reactivated",
            )

        session.status = status
        if status == "active":
            session.is_active = True
            session.completed_at = None
        else:
            session.is_active = False
            if session.completed_at is None:
                session.completed_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(session)
    return {"status": "success", "session": serialize_sessions(db, current_user, [session])[0]}


@router.delete("/sessions/{session_id}")
def delete_game_session(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user = lock_user_for_mutation(db, current_user.id)
    session = get_owned_session(db, current_user, session_id, for_update=True)
    scoped_filter = {
        "user_id": current_user.id,
        "game_session_id": session.id,
    }

    db.query(Holding).filter_by(**scoped_filter).delete(synchronize_session=False)
    db.query(Transaction).filter_by(**scoped_filter).delete(synchronize_session=False)
    db.query(PortfolioSnapshot).filter_by(**scoped_filter).delete(synchronize_session=False)
    db.delete(session)
    db.commit()

    return {"status": "success", "deleted_session_id": session_id}


@router.get("/sessions/{session_id}/status")
def get_game_session_status(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    return build_session_status(db, current_user, session)


@router.get("/sessions/{session_id}/summary")
def get_game_session_summary(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    return build_session_summary(db, current_user, session)


@router.get("/sessions/{session_id}/result")
def get_game_session_result(
    session_id: SessionId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_owned_session(db, current_user, session_id)
    return build_session_result(db, current_user, session)


@router.post("/new", dependencies=[Depends(enforce_session_create_rate_limit)])
def start_new_game(
    request: NewGameRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Compatibility alias for legacy clients. It creates a separate session and
    # no longer resets existing game data.
    session = create_session(
        db,
        current_user,
        title="Trading Simulation",
        duration_days=request.duration_days,
        starting_balance_krw=request.starting_balance_krw,
        starting_balance_usd=0.0,
    )
    return {
        "status": "success",
        "session": {
            "id": session.id,
            "title": session.title,
            "status": resolve_session_lifecycle_state(session),
            "starting_balance_krw": session.starting_balance_krw,
            "starting_balance_usd": session.starting_balance_usd or 0.0,
            "cash_krw": session.cash_krw or 0.0,
            "cash_usd": session.cash_usd or 0.0,
            "duration_days": session.duration_days,
            "start_date": session.start_date.isoformat(),
            "end_date": session.end_date.isoformat(),
        },
    }


@router.get("/status")
def game_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_current_session(db, current_user)
    if not session:
        return {"active": False}
    return build_session_status(db, current_user, session)


@router.get("/history")
def game_history(
    limit: int = 100,
    offset: PageOffset = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sessions = [
        session
        for session in (
            db.query(GameSession)
            .filter(GameSession.user_id == current_user.id)
            .order_by(GameSession.start_date.desc(), GameSession.id.desc())
            .all()
        )
        if resolve_session_lifecycle_state(session) != "active"
    ]
    start = max(0, offset)
    sessions = sessions[start : start + max(1, min(limit, 1000))]

    return [
        {
            "id": s.id,
            "title": s.title,
            "status": resolve_session_lifecycle_state(s),
            "starting_balance_krw": s.starting_balance_krw,
            "starting_balance_usd": s.starting_balance_usd or 0.0,
            "cash_krw": s.cash_krw or 0.0,
            "cash_usd": s.cash_usd or 0.0,
            "final_value_krw": s.final_value_krw,
            "final_return_pct": s.final_return_pct,
            "duration_days": s.duration_days,
            "start_date": s.start_date.isoformat(),
            "end_date": s.end_date.isoformat(),
        }
        for s in sessions
    ]


@router.get(
    "/benchmark/{index}",
    dependencies=[Depends(enforce_market_data_rate_limit)],
)
def benchmark(index: str, days: int = Query(default=90, ge=2, le=3650)):
    if index.upper() not in BENCHMARK_SYMBOLS:
        raise HTTPException(status_code=404, detail="Unknown benchmark index")
    data = get_benchmark_data(index, days)
    if not data:
        raise HTTPException(status_code=503, detail="Benchmark data unavailable")
    return data


@router.get("/summary")
def game_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = get_current_session(db, current_user)
    if not session:
        return {"active": False}
    return build_session_summary(db, current_user, session)
