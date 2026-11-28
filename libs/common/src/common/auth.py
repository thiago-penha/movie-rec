"""Access tokens (JWT) and the FastAPI dependencies that check them (spec §3.4).

`api` issues the tokens at login; `api` and `recommender` both verify them with the
same JWT_SECRET. A JWT carries its own proof (an HMAC signature over its content), so
the recommender never has to ask the api "who is this?".
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from common.config import get_settings
from common.db import get_session
from common.errors import ApiError
from common.models import User

ALGORITHM = "HS256"
ACCESS_TOKEN_LIFETIME = timedelta(minutes=60)  # spec §8.1; no refresh tokens (decision 006)
EXAMPLE_SECRET = "change-me-to-a-long-random-string"  # the value in .env.example

# auto_error=False: a missing header is not an error here, get_optional_user allows it.
_bearer = HTTPBearer(auto_error=False)


def _secret() -> str:
    secret = get_settings().jwt_secret
    value = secret.get_secret_value() if secret else ""
    # HS256 is only as strong as its key: a short or published one lets anyone forge
    # tokens for any user.
    if len(value) < 32 or value == EXAMPLE_SECRET:
        raise RuntimeError(
            "JWT_SECRET must be at least 32 random characters, not the example value. "
            'Generate one: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return value


def _unauthorized(code: str, detail: str) -> ApiError:
    # WWW-Authenticate tells HTTP clients which scheme to use (RFC 6750).
    return ApiError(401, code, detail, headers={"WWW-Authenticate": "Bearer"})


def create_access_token(user_id: uuid.UUID) -> tuple[str, int]:
    """A signed token for this user, and its lifetime in seconds."""
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": now, "exp": now + ACCESS_TOKEN_LIFETIME}
    token = jwt.encode(claims, _secret(), algorithm=ALGORITHM)
    return token, int(ACCESS_TOKEN_LIFETIME.total_seconds())


def user_id_from_token(token: str) -> uuid.UUID:
    try:
        # algorithms is pinned: never let the token's own header choose how it is
        # checked (the classic "alg": "none" forgery). decode() also rejects a bad
        # signature and an expired "exp".
        claims = jwt.decode(
            token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
        )
        return uuid.UUID(claims["sub"])
    except jwt.ExpiredSignatureError:
        raise _unauthorized("token_expired", "Your session has expired. Log in again.") from None
    except (jwt.InvalidTokenError, ValueError):
        raise _unauthorized("invalid_token", "Invalid access token.") from None


def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> User | None:
    """The logged-in user, or None without a token. A bad token is a 401, not anonymous:
    silently ignoring it would hide an expired session from the user."""
    if credentials is None:
        return None
    user = session.get(User, user_id_from_token(credentials.credentials))
    if user is None:  # a valid token for an account deleted since
        raise _unauthorized("invalid_token", "Invalid access token.")
    return user


def get_current_user(user: Annotated[User | None, Depends(get_optional_user)]) -> User:
    if user is None:
        raise _unauthorized("not_authenticated", "Log in to use this.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_optional_user)]
