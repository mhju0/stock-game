"""Who is playing a historical game: a signed-in account or a guest credential."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.services.historical_session_service import HistoricalOwner, get_historical_guest
from app.services.history_service import require_historical_schema

optional_bearer = HTTPBearer(auto_error=False)


def get_historical_owner(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(optional_bearer)],
    guest_credential: Annotated[str | None, Header(alias="X-Historical-Guest", min_length=32, max_length=128)] = None,
) -> HistoricalOwner:
    require_historical_schema(db)
    if request.headers.get("Authorization") is not None and guest_credential is not None:
        raise HTTPException(status_code=400, detail="Choose one historical identity")
    if guest_credential is not None:
        guest = get_historical_guest(db, guest_credential)
        if guest["claimed_user_id"] is not None:
            raise HTTPException(status_code=401, detail="Guest saves were transferred")
        return HistoricalOwner(guest_id=guest["id"])
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    user = get_current_user(request, credentials, db)
    return HistoricalOwner(user_id=user.id)
