"""Sessions: signing out, rotating a refresh token, and catching a replay.

A token that cannot be revoked is a token that outlives the decision to trust it,
so these tests cover the three ways the session table earns its keep: logout ends
the session at once, a refresh token works exactly once, and a second use of an
already-rotated token ends the session instead of extending it.
"""

import jwt
from fastapi.testclient import TestClient

from app.core.config import get_settings

PASSWORD = "correct horse battery"


def _sign_in(client: TestClient, email: str = "asha@example.com") -> dict:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


def _me(client: TestClient, access_token: str):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_token}"})


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def test_tokens_carry_the_id_of_the_session_they_belong_to(client: TestClient) -> None:
    tokens = _sign_in(client)

    assert _claims(tokens["access_token"])["sid"] == _claims(tokens["refresh_token"])["sid"]


def test_logout_ends_the_session_immediately(client: TestClient) -> None:
    tokens = _sign_in(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    assert client.post("/api/auth/logout", headers=headers).status_code == 204

    assert _me(client, tokens["access_token"]).status_code == 401
    assert _me(client, tokens["access_token"]).json()["error"]["code"] == "SESSION_REVOKED"


def test_logout_works_from_the_refresh_token_alone(client: TestClient) -> None:
    """The browser may have lost its access token; the refresh token still has to die."""
    tokens = _sign_in(client)

    response = client.post("/api/auth/logout", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 204
    assert _me(client, tokens["access_token"]).status_code == 401
    retry = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert retry.status_code == 401


def test_signing_out_on_one_device_leaves_the_other_device_signed_in(client: TestClient) -> None:
    first = _sign_in(client)
    second = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).json()

    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {first['access_token']}"})

    assert _me(client, first["access_token"]).status_code == 401
    assert _me(client, second["access_token"]).status_code == 200


def test_a_refresh_token_works_once_and_returns_its_replacement(client: TestClient) -> None:
    tokens = _sign_in(client)

    first = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert first.status_code == 200
    replacement = first.json()["refresh_token"]
    assert replacement != tokens["refresh_token"]
    assert _me(client, first.json()["access_token"]).status_code == 200
    second = client.post("/api/auth/refresh", json={"refresh_token": replacement})
    assert second.status_code == 200


def test_a_replayed_refresh_token_is_refused_and_ends_the_session(client: TestClient) -> None:
    """A copy of a rotated token is the signature of a theft, so the session goes."""
    tokens = _sign_in(client)
    replacement = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).json()[
        "refresh_token"
    ]

    replay = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "INVALID_TOKEN"
    # The thief's replay also locks out the device that held the real token, which
    # is the point: a reissued pair would have left the copy working.
    assert client.post("/api/auth/refresh", json={"refresh_token": replacement}).status_code == 401


def test_rotating_extends_the_refresh_token_life(client: TestClient) -> None:
    tokens = _sign_in(client)
    original = _claims(tokens["refresh_token"])["exp"]

    rotated = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).json()[
        "refresh_token"
    ]

    assert _claims(rotated)["exp"] >= original
    assert get_settings().refresh_token_minutes > get_settings().access_token_minutes


def test_an_access_token_without_a_session_is_refused(client: TestClient) -> None:
    """A token minted before sessions existed, or by another path, proves nothing."""
    tokens = _sign_in(client)
    claims = _claims(tokens["access_token"])
    claims.pop("sid")
    forged = jwt.encode(claims, get_settings().jwt_secret, algorithm=get_settings().jwt_algorithm)

    response = _me(client, forged)

    assert response.status_code == 401
