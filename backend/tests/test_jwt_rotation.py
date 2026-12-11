"""A signing key can be rotated without signing everyone out, and only then."""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import jwt_key_id

PASSWORD = "correct horse battery"


@pytest.fixture
def signed_in(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    login = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def rotating(monkeypatch) -> str:
    """A rotation in flight: the current key is new, the previous one still verifies."""
    settings = get_settings()
    old = settings.jwt_secret
    monkeypatch.setattr(settings, "jwt_secret_previous", old)
    monkeypatch.setattr(settings, "jwt_secret", "a-new-signing-secret-for-the-rotation-window-01")
    return old


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def _token(
    secret: str, *, kid: str | None = None, minutes: int = 15, sub: str | None = None, sid: str | None = None
) -> str:
    """A token in this API's own shape, signed by whichever key we say."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub or str(uuid.uuid4()),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "jti": uuid.uuid4().hex,
    }
    if sid:
        payload["sid"] = sid
    headers = {"kid": kid} if kid else None
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm, headers=headers)


def test_a_token_signed_by_the_previous_key_still_verifies(
    client: TestClient, rotating: str, signed_in: dict
) -> None:
    """The whole point of the overlap: a session issued before the rotation survives it."""
    claims = _claims(signed_in["Authorization"].split(" ", 1)[1])
    before = _token(rotating, kid=jwt_key_id(rotating), sub=claims["sub"], sid=claims["sid"])

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {before}"})

    assert response.status_code == 200
    assert response.json()["email"] == "asha@example.com"


def test_a_token_signed_by_neither_key_is_refused(client: TestClient, rotating: str) -> None:
    stranger = "a-secret-that-was-never-this-deployment-s-signing-key"

    response = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {_token(stranger, kid=jwt_key_id(stranger))}"}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_a_token_that_names_a_key_we_do_not_hold_is_refused_even_when_well_signed(
    client: TestClient, rotating: str
) -> None:
    """A key id is a claim about which key signed this, and it is checked."""
    settings = get_settings()

    forged = _token(settings.jwt_secret, kid="0000000000000000")

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_a_token_with_no_key_id_still_works_during_the_rotation(
    client: TestClient, rotating: str, signed_in: dict
) -> None:
    """Tokens issued before key ids existed must not become worthless at a rotation."""
    claims = _claims(signed_in["Authorization"].split(" ", 1)[1])
    legacy = _token(get_settings().jwt_secret, sub=claims["sub"], sid=claims["sid"])

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy}"})

    assert response.status_code == 200


def test_a_new_token_names_the_current_key(client: TestClient, rotating: str, signed_in: dict) -> None:
    """What this deployment signs has to say which key signed it, or the next rotation is blind."""
    token = signed_in["Authorization"].split(" ", 1)[1]

    header = jwt.get_unverified_header(token)

    assert header["kid"] == jwt_key_id(get_settings().jwt_secret)


def test_an_expired_token_from_the_previous_key_is_reported_as_expired(
    client: TestClient, rotating: str
) -> None:
    expired = _token(rotating, kid=jwt_key_id(rotating), minutes=-5)

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"
