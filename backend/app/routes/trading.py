from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.schemas import BuyRequest, ExchangeRequest, SellRequest, SessionId
from app.services.trading_service import buy_stock, sell_stock, exchange_currency
from app.auth import get_current_user
from app.models import User
from app.services.public_rate_limit import enforce_trade_rate_limit

# Every route here writes a transaction and a snapshot row, so the throttle
# belongs on the router rather than being remembered per route.
router = APIRouter(
    tags=["trading"],
    dependencies=[Depends(enforce_trade_rate_limit)],
)

# Optional. A client that resends an order with the same key gets the original
# result back instead of a second execution.
IdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
]


@router.post("/trade/buy")
def buy(request: BuyRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user), idempotency_key: IdempotencyKey = None):
    try:
        result = buy_stock(db, user_id=current_user.id, ticker=request.ticker, quantity=request.quantity, client_request_id=idempotency_key)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trade/sell")
def sell(request: SellRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user), idempotency_key: IdempotencyKey = None):
    try:
        result = sell_stock(db, user_id=current_user.id, ticker=request.ticker, quantity=request.quantity, client_request_id=idempotency_key)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/trade/exchange")
def exchange(request: ExchangeRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user), idempotency_key: IdempotencyKey = None):
    try:
        result = exchange_currency(db, user_id=current_user.id, from_currency=request.from_currency, to_currency=request.to_currency, amount=request.amount, client_request_id=idempotency_key)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/game/sessions/{session_id}/trade/buy")
def buy_for_session(
    session_id: SessionId,
    request: BuyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    idempotency_key: IdempotencyKey = None,
):
    try:
        return buy_stock(
            db,
            user_id=current_user.id,
            ticker=request.ticker,
            quantity=request.quantity,
            game_session_id=session_id,
            client_request_id=idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/game/sessions/{session_id}/trade/sell")
def sell_for_session(
    session_id: SessionId,
    request: SellRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    idempotency_key: IdempotencyKey = None,
):
    try:
        return sell_stock(
            db,
            user_id=current_user.id,
            ticker=request.ticker,
            quantity=request.quantity,
            game_session_id=session_id,
            client_request_id=idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/game/sessions/{session_id}/trade/exchange")
def exchange_for_session(
    session_id: SessionId,
    request: ExchangeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    idempotency_key: IdempotencyKey = None,
):
    try:
        return exchange_currency(
            db,
            user_id=current_user.id,
            from_currency=request.from_currency,
            to_currency=request.to_currency,
            amount=request.amount,
            game_session_id=session_id,
            client_request_id=idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
