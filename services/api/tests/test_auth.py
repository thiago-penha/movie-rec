import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import auth
from api.main import app
from common.models import User

client = TestClient(app)
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    # The limiter counts in memory per client IP, and every test comes from the same
    # TestClient address: start each test with empty counters.
    auth.limiter.reset()


def register(email="ana@example.com", password=PASSWORD, display_name="Ana"):
    return client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )


def login(email="ana@example.com", password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_then_login_then_me(db_session) -> None:
    registered = register()
    assert registered.status_code == 201
    assert registered.json()["user"]["display_name"] == "Ana"

    logged_in = login()
    assert logged_in.status_code == 200
    body = logged_in.json()
    assert body["expires_in"] == 3600
    assert body["token_type"] == "bearer"

    me = client.get("/api/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == registered.json()["user"]


def test_passwords_are_stored_as_argon2id_hashes_and_never_logged(db_session, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    register()
    login()

    stored = db_session.scalar(select(User.password_hash))
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in stored
    assert PASSWORD not in caplog.text


def test_wrong_password_and_unknown_email_get_the_same_401(db_session) -> None:
    register()

    wrong_password = login(password="not the password")
    unknown_email = login(email="nobody@example.com")

    for response in (wrong_password, unknown_email):
        assert response.status_code == 401
        assert response.json()["code"] == "invalid_credentials"
    # Same message: the response must not reveal whether the email has an account.
    assert wrong_password.json() == unknown_email.json()


def test_duplicate_email_is_a_409_in_any_letter_case(db_session) -> None:
    register()
    duplicate = register(email="ANA@Example.com")

    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "email_taken"
    # Logging in also ignores the case (citext column).
    assert login(email="Ana@EXAMPLE.com").status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"password": "short"},
        {"email": "not-an-email"},
        {"display_name": "   "},
        {"password": "x" * 129},
    ],
)
def test_register_validates_its_input(db_session, changes) -> None:
    assert register(**changes).status_code == 422


def test_me_needs_a_valid_token(db_session) -> None:
    token = register().json()["access_token"]

    missing = client.get("/api/me")
    tampered = client.get("/api/me", headers=bearer(token[:-3] + "abc"))

    assert missing.status_code == 401
    assert missing.json()["code"] == "not_authenticated"
    assert tampered.status_code == 401
    assert tampered.json()["code"] == "invalid_token"
    assert missing.headers["WWW-Authenticate"] == "Bearer"


def test_expired_token_is_a_401(db_session, monkeypatch) -> None:
    from datetime import timedelta

    from common import auth as common_auth

    monkeypatch.setattr(common_auth, "ACCESS_TOKEN_LIFETIME", timedelta(seconds=-1))
    token = register().json()["access_token"]

    response = client.get("/api/me", headers=bearer(token))

    assert response.status_code == 401
    assert response.json()["code"] == "token_expired"


def test_login_attempts_are_rate_limited(db_session) -> None:
    statuses = [login(password=f"guess {i}").status_code for i in range(11)]

    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429
    assert login().json()["code"] == "rate_limited"
