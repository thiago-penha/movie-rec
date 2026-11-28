import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from pydantic import SecretStr

from common import auth
from common.auth import ALGORITHM, create_access_token, user_id_from_token
from common.config import get_settings
from common.errors import ApiError


def secret() -> str:
    return get_settings().jwt_secret.get_secret_value()


def code_of(token: str) -> str:
    with pytest.raises(ApiError) as error:
        user_id_from_token(token)
    assert error.value.status_code == 401
    return error.value.code


def test_a_token_carries_the_user_id_and_expires_in_an_hour() -> None:
    user_id = uuid.uuid4()
    token, expires_in = create_access_token(user_id)

    assert user_id_from_token(token) == user_id
    assert expires_in == 3600


def test_tampered_tokens_are_rejected() -> None:
    token, _ = create_access_token(uuid.uuid4())
    header, payload, signature = token.split(".")
    # Claim to be someone else, keeping the old signature.
    other = jwt.encode({"sub": str(uuid.uuid4()), "exp": 9999999999}, "x" * 32, ALGORITHM)
    forged = f"{header}.{other.split('.')[1]}.{signature}"

    assert code_of(forged) == "invalid_token"
    assert code_of(token[:-2] + ("AA" if not token.endswith("AA") else "BB")) == "invalid_token"
    assert code_of("not-a-jwt") == "invalid_token"


def test_a_token_signed_with_another_secret_is_rejected() -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": datetime.now(UTC) + timedelta(hours=1)},
        "another-secret-of-at-least-32-characters!!",
        ALGORITHM,
    )
    assert code_of(token) == "invalid_token"


def test_unsigned_alg_none_tokens_are_rejected() -> None:
    # The classic forgery: no signature, and a header saying none is needed.
    token = jwt.encode({"sub": str(uuid.uuid4()), "exp": 9999999999}, None, algorithm="none")
    assert code_of(token) == "invalid_token"


def test_expired_tokens_get_their_own_code() -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": datetime.now(UTC) - timedelta(seconds=1)},
        secret(),
        ALGORITHM,
    )
    assert code_of(token) == "token_expired"


@pytest.mark.parametrize("value", [None, "short", auth.EXAMPLE_SECRET])
def test_weak_or_example_secrets_are_refused(monkeypatch, value) -> None:
    settings = SimpleNamespace(jwt_secret=SecretStr(value) if value else None)
    monkeypatch.setattr(auth, "get_settings", lambda: settings)

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_access_token(uuid.uuid4())
