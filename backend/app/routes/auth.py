import secrets
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.auth import DEMO_USERNAME, create_access_token, hash_password, is_demo_owner, verify_password
from app.schemas import NO_NUL_PATTERN
from app.services.auth_rate_limit import (
    LOGIN_GLOBAL_LIMIT,
    LOGIN_IDENTITY_LIMIT,
    LOGIN_IP_LIMIT,
    LOGIN_WINDOW_SECONDS,
    REGISTER_GLOBAL_LIMIT,
    REGISTER_IDENTITY_LIMIT,
    REGISTER_IP_LIMIT,
    REGISTER_WINDOW_SECONDS,
    client_address,
    enforce_auth_rate_limit,
    enforce_request_rate_limit,
    register_identity_failure,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Verified against when no account matches, so an unknown username costs the
# same bcrypt work as a wrong password. The plaintext is random and discarded.
PLACEHOLDER_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def _reserved_name_key(username: str) -> str:
    """Fold case, width and surrounding space, so " Demo" and "ｄｅｍｏ" read as "demo"."""
    return unicodedata.normalize("NFKC", username).strip().casefold()


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("username")
    @classmethod
    def validate_username_characters(cls, value: str) -> str:
        """Refuse names that look identical to another name on screen.

        Applies to new accounts only; login accepts whatever was registered.
        """
        if value != value.strip():
            raise ValueError("Username cannot start or end with a space")
        # C*: control, format (zero-width, direction overrides), unassigned.
        # Zl/Zp: line and paragraph separators.
        if any(unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp") for ch in value):
            raise ValueError("Username contains an invisible or control character")
        return value

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes")
        if not any(character.isalpha() for character in value):
            raise ValueError("Password must contain a letter")
        if not any(character.isdigit() for character in value):
            raise ValueError("Password must contain a number")
        return value


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50, pattern=NO_NUL_PATTERN)
    password: str = Field(min_length=1, max_length=72)
    manage_demo: bool = False

    @field_validator("password")
    @classmethod
    def validate_bcrypt_input_length(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes")
        return value


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    enforce_auth_rate_limit(
        "register",
        body.username,
        client_address(request),
        identity_limit=REGISTER_IDENTITY_LIMIT,
        ip_limit=REGISTER_IP_LIMIT,
        global_limit=REGISTER_GLOBAL_LIMIT,
        window_seconds=REGISTER_WINDOW_SECONDS,
    )
    if _reserved_name_key(body.username) == DEMO_USERNAME or db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=409, detail="Username already taken")
    user = User(username=body.username, hashed_password=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Another request registered the same name between the check and the insert.
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already taken")
    db.refresh(user)
    token = create_access_token(user.id, user.username)
    return {"access_token": token, "token_type": "bearer", "user_id": user.id, "username": user.username}


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    # Address and process ceilings first: they bound how many password hashes a
    # single client can force before any verification runs.
    enforce_request_rate_limit(
        "login",
        client_address(request),
        ip_limit=LOGIN_IP_LIMIT,
        global_limit=LOGIN_GLOBAL_LIMIT,
        window_seconds=LOGIN_WINDOW_SECONDS,
    )
    user = db.query(User).filter(User.username == body.username).first()
    has_password = bool(user and user.hashed_password)
    password_matches = verify_password(
        body.password, user.hashed_password if has_password else PLACEHOLDER_PASSWORD_HASH
    )
    if not has_password or not password_matches or (body.manage_demo and not is_demo_owner(user)):
        # Charged only on failure, so nobody can spend an account's budget from
        # elsewhere and leave the owner's correct password meeting a 429.
        register_identity_failure(
            "login",
            body.username,
            identity_limit=LOGIN_IDENTITY_LIMIT,
            window_seconds=LOGIN_WINDOW_SECONDS,
        )
        raise HTTPException(status_code=401, detail="Invalid username or password")
    if body.manage_demo:
        demo = db.query(User).filter(User.username == DEMO_USERNAME).first()
        if demo is None:
            raise HTTPException(status_code=503, detail="Demo account is unavailable")
        token = create_access_token(demo.id, demo.username, demo_owner_id=user.id)
        return {"access_token": token, "token_type": "bearer", "user_id": demo.id, "username": demo.username}
    token = create_access_token(user.id, user.username)
    return {"access_token": token, "token_type": "bearer", "user_id": user.id, "username": user.username}
