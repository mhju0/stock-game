import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, PortfolioSnapshot
from app.auth import get_current_user
from app.services.exchange_service import get_exchange_rate
from app.services.game_session_service import (
    ensure_session_cash_initialized,
    get_current_session,
    get_owned_session,
    lock_user_for_mutation,
    sync_legacy_user_balance,
)

router = APIRouter(prefix="/admin", tags=["admin"])

class FundsRequest(BaseModel):
    currency: str
    amount: float = Field(gt=0, allow_inf_nan=False)

def require_dev_tools_enabled():
    if os.environ.get("ENABLE_DEV_TOOLS", "").lower() != "true":
        raise HTTPException(status_code=404, detail="Not found")

def _adjust_funds(request: FundsRequest, db: Session, current_user: User, direction: int) -> dict:
    """Add or remove development cash in the portfolio the user is playing.

    A game session owns its cash and its snapshots, so the change goes to the
    current session; User.balance_* is only the legacy mirror. With no session
    the legacy balance and the legacy (unscoped) snapshots are changed.
    """
    require_dev_tools_enabled()
    currency = request.currency.upper()
    if currency not in ("KRW", "USD"):
        raise HTTPException(status_code=400, detail="Only KRW and USD supported")
    user = lock_user_for_mutation(db, current_user.id)
    session = get_current_session(db, user)
    if session:
        session = get_owned_session(db, user, session.id, for_update=True)
        ensure_session_cash_initialized(session, user)

    owner, field = (session, f"cash_{currency.lower()}") if session else (user, f"balance_{currency.lower()}")
    amount = request.amount * direction
    balance = getattr(owner, field) or 0.0
    if balance + amount < 0:
        raise HTTPException(status_code=400, detail=f"Not enough {currency}")
    setattr(owner, field, balance + amount)

    if session:
        rate = get_exchange_rate() if currency == "USD" else 1
        session.starting_balance_krw += amount * rate
        sync_legacy_user_balance(user, session)

    # Time travel: move this portfolio's past snapshots with the cash baseline,
    # each at its own exchange rate, so return percentages stay comparable.
    snapshots = db.query(PortfolioSnapshot).filter(
        PortfolioSnapshot.user_id == user.id,
        PortfolioSnapshot.game_session_id == session.id if session
        else PortfolioSnapshot.game_session_id.is_(None),
    ).all()
    for snapshot in snapshots:
        if currency == "KRW":
            snapshot.cash_krw += amount
            snapshot.total_value_krw += amount
        else:
            snapshot.cash_usd += amount
            snapshot.total_value_krw += amount * snapshot.exchange_rate

    db.commit()
    return {
        "status": "success",
        "added" if direction > 0 else "removed": request.amount,
        "currency": currency,
        "balance": {"krw": user.balance_krw, "usd": user.balance_usd},
    }


@router.post("/add-funds")
def add_funds(request: FundsRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _adjust_funds(request, db, current_user, 1)


@router.post("/remove-funds")
def remove_funds(request: FundsRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _adjust_funds(request, db, current_user, -1)
