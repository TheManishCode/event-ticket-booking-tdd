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


def _cookie(client: TestClient) -> str | None:
    """The refresh token as the browser holds it: in the jar, not in the JSON."""
    return client.cookies.get("refresh_token")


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

    assert _claims(tokens["access_token"])["sid"] == _claims(_cookie(client) or "")["sid"]


def test_logout_ends_the_session_immediately(client: TestClient) -> None:
    tokens = _sign_in(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert _cookie(client) is None

    assert _me(client, tokens["access_token"]).status_code == 401
    assert _me(client, tokens["access_token"]).json()["error"]["code"] == "SESSION_REVOKED"


def test_logout_works_from_the_refresh_cookie_alone(client: TestClient) -> None:
    """The browser may have lost its access token; the cookie still has to die."""
    tokens = _sign_in(client)

    response = client.post("/api/auth/logout")

    assert response.status_code == 204
    assert _me(client, tokens["access_token"]).status_code == 401
    assert _cookie(client) is None
    assert client.post("/api/auth/refresh").status_code == 401


def test_signing_out_on_one_device_leaves_the_other_device_signed_in(client: TestClient) -> None:
    first = _sign_in(client)
    second = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD}).json()

    # One browser, one cookie jar, so the second device's cookie is cleared here to
    # stand in for the second device being a different browser.
    client.cookies.clear()
    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {first['access_token']}"})

    assert _me(client, first["access_token"]).status_code == 401
    assert _me(client, second["access_token"]).status_code == 200


def test_a_refresh_cookie_works_once_and_is_replaced(client: TestClient) -> None:
    _sign_in(client)
    original = _cookie(client)

    first = client.post("/api/auth/refresh")

    assert first.status_code == 200
    assert _cookie(client) != original
    assert _me(client, first.json()["access_token"]).status_code == 200
    assert client.post("/api/auth/refresh").status_code == 200


def test_a_replayed_refresh_token_is_refused_and_ends_the_session(client: TestClient) -> None:
    """A copy of a rotated token is the signature of a theft, so the session goes."""
    _sign_in(client)
    stolen = _cookie(client) or ""
    client.post("/api/auth/refresh")
    replacement = _cookie(client) or ""
    assert replacement and replacement != stolen

    # The thief has the old token and no cookie, which is the shape a real replay
    # takes: the browser's jar is not theirs to use.
    replay = client.post("/api/auth/refresh", json={"refresh_token": stolen})

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "INVALID_TOKEN"
    # The replay also ends the session the real device was holding, which is the
    # point: a reissued pair would have left the copy working.
    assert client.post("/api/auth/refresh").status_code == 401


def test_rotating_extends_the_refresh_token_life(client: TestClient) -> None:
    _sign_in(client)
    original = _claims(_cookie(client) or "")["exp"]

    assert client.post("/api/auth/refresh").status_code == 200

    assert _claims(_cookie(client) or "")["exp"] >= original
    assert get_settings().refresh_token_minutes > get_settings().access_token_minutes


def test_an_access_token_without_a_session_is_refused(client: TestClient) -> None:
    """A token minted before sessions existed, or by another path, proves nothing."""
    tokens = _sign_in(client)
    claims = _claims(tokens["access_token"])
    claims.pop("sid")
    forged = jwt.encode(claims, get_settings().jwt_secret, algorithm=get_settings().jwt_algorithm)

    response = _me(client, forged)

    assert response.status_code == 401


def test_the_refresh_cookie_is_unreadable_by_page_script_and_scoped_to_auth(client: TestClient) -> None:
    """The attributes are the security property, so assert them on the wire."""
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})

    response = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "path=/api/auth" in cookie
    assert "samesite=lax" in cookie
    assert "domain=" not in cookie
    assert "secure" not in cookie  # development is served over plain http


def test_the_cookie_is_secure_in_production(monkeypatch, client: TestClient) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "refresh_cookie_secure", None)
    monkeypatch.setattr(settings, "environment", "production")
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})

    response = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})

    assert "secure" in response.headers["set-cookie"].lower()


def test_the_secure_cookie_is_named_so_a_browser_enforces_it(monkeypatch, client: TestClient) -> None:
    """A __Secure- name is a promise the browser checks; a plain one is only a habit."""
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "refresh_cookie_secure", None)
    monkeypatch.setattr(settings, "environment", "production")
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})

    response = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})

    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Secure-refresh_token=")
    assert "secure" in cookie.lower()


def test_a_secure_cookie_still_refreshes_and_logs_out(client: TestClient, monkeypatch) -> None:
    """The prefix has to be read back too, or every reload in production is a logout."""
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "refresh_cookie_secure", None)
    monkeypatch.setattr(settings, "environment", "production")
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    login = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    token = login.cookies.get("__Secure-refresh_token")
    assert token, login.headers["set-cookie"]
    # Sent by hand: the test client speaks http, and a browser would not carry a
    # Secure cookie over it. The name the app reads back is what is under test.
    jar = {"__Secure-refresh_token": token}

    refreshed = client.post("/api/auth/refresh", cookies=jar)
    assert refreshed.status_code == 200, refreshed.text

    logged_out = client.post("/api/auth/logout", cookies=jar)
    assert logged_out.status_code in (200, 204), logged_out.text


def test_a_plain_http_run_does_not_use_the_secure_name(client: TestClient) -> None:
    """A __Secure- cookie over http is one the browser throws away."""
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})

    response = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})

    assert response.headers["set-cookie"].startswith("refresh_token=")
