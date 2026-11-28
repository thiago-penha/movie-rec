"""Register, log in and /me (spec §8.1)."""

import re
import uuid
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.auth import CurrentUser, create_access_token
from common.db import get_session
from common.errors import ApiError
from common.models import User

# argon2id with the library's defaults (RFC 9106 settings): slow and memory-hungry on
# purpose, so a stolen table of hashes is expensive to brute-force. The hash string
# carries its own salt and parameters ("$argon2id$v=19$m=...").
hasher = PasswordHasher()
# Compared against when the email is unknown, so "no such user" takes as long as
# "wrong password" and response times do not reveal which emails have accounts.
_DUMMY_HASH = hasher.hash("not-a-real-password")

# Per client IP, kept in this process's memory (one uvicorn worker). shortcut: behind
# Caddy every request comes from Caddy's IP; Phase 13 must trust X-Forwarded-For
# (uvicorn --proxy-headers) or all users share one limit.
limiter = Limiter(key_func=get_remote_address)

# Deliberately loose: "something@something.something". Real validation is sending an
# email, which this app never does.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

router = APIRouter()


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    # Upper bound: hashing a megabyte-long "password" would be a cheap way to burn CPU.
    password: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip()
        if not EMAIL.match(value):
            raise ValueError("not a valid email address")
        return value


class RegisterRequest(Credentials):
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=50)

    @field_validator("display_name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


def _token_response(user: User) -> TokenResponse:
    token, expires_in = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserOut(id=user.id, email=user.email, display_name=user.display_name),
    )


@router.post("/auth/register", status_code=201, responses={409: {}})
@limiter.limit("5/minute")
def register(
    request: Request,  # slowapi reads the client IP from it
    body: RegisterRequest,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    user = User(
        email=body.email, password_hash=hasher.hash(body.password), display_name=body.display_name
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        # The unique index on users.email (citext: any letter case) decides, so two
        # simultaneous registrations cannot both win.
        session.rollback()
        raise ApiError(409, "email_taken", "An account with this email already exists.") from None
    return _token_response(user)


@router.post("/auth/login", responses={401: {}})
@limiter.limit("10/minute")
def login(
    request: Request,
    body: Credentials,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    user = session.scalar(select(User).where(User.email == body.email))
    try:
        hasher.verify(user.password_hash if user else _DUMMY_HASH, body.password)
    except VerificationError:
        user = None
    if user is None:
        # One message for both cases: do not tell an attacker which emails exist.
        raise ApiError(401, "invalid_credentials", "Wrong email or password.")
    if hasher.check_needs_rehash(user.password_hash):
        # Stronger default parameters in a newer argon2-cffi: upgrade on the next login.
        user.password_hash = hasher.hash(body.password)
        session.commit()
    return _token_response(user)


@router.get("/me", responses={401: {}})
def me(user: CurrentUser) -> UserOut:
    return UserOut(id=user.id, email=user.email, display_name=user.display_name)
