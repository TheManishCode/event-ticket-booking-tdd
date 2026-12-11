"""Changing a password from a signed-in session: old password, factor, and other sessions."""

from fastapi.testclient import TestClient

from app.core.totp import code_for, counter_at

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a different phrase entirely"
EMAIL = "asha@example.com"


def _signed_in(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    body = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def _change(client: TestClient, headers: dict, **overrides) -> object:
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    body.update(overrides)
    return client.post("/api/auth/change-password", headers=headers, json=body)


def test_the_password_changes_and_the_new_one_signs_in(client: TestClient) -> None:
    headers = _signed_in(client)

    assert _change(client, headers).status_code == 204

    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 401
    assert (
        client.post("/api/auth/login", json={"email": EMAIL, "password": NEW_PASSWORD}).status_code
        == 200
    )


def test_the_current_password_is_required(client: TestClient) -> None:
    headers = _signed_in(client)

    response = _change(client, headers, current_password="not the password at all")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_CURRENT_PASSWORD"
    # Nothing changed.
    assert (
        client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code
        == 200
    )


def test_other_sessions_end_and_this_one_keeps_working(client: TestClient) -> None:
    first = _signed_in(client)
    second = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    other = {"Authorization": f"Bearer {second['access_token']}"}

    assert _change(client, first).status_code == 204

    # The session that made the change is still usable.
    assert client.get("/api/auth/me", headers=first).status_code == 200
    # The other one is not, and says so rather than pretending the token is junk.
    ended = client.get("/api/auth/me", headers=other)
    assert ended.status_code == 401
    assert ended.json()["error"]["code"] == "SESSION_REVOKED"


def test_a_new_password_that_is_a_pattern_is_refused(client: TestClient) -> None:
    headers = _signed_in(client)

    response = _change(client, headers, new_password="passwordpassword")

    assert response.status_code == 422


def test_an_account_with_a_factor_cannot_change_its_password_without_a_code(
    client: TestClient,
) -> None:
    headers = _signed_in(client)
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    client.post(
        "/api/auth/mfa/enable", headers=headers, json={"code": code_for(secret, counter_at())}
    )

    without = _change(client, headers)

    assert without.status_code == 400
    assert without.json()["error"]["code"] == "MFA_CODE_REQUIRED"

    with_code = _change(client, headers, code=code_for(secret, counter_at() + 1))
    assert with_code.status_code == 204


def test_a_wrong_code_is_refused(client: TestClient) -> None:
    headers = _signed_in(client)
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    client.post(
        "/api/auth/mfa/enable", headers=headers, json={"code": code_for(secret, counter_at())}
    )

    response = _change(client, headers, code="000000")

    assert response.status_code == 401
    # The password did not change, and the account is not locked by one wrong code.
    assert (
        client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code
        == 200
    )
