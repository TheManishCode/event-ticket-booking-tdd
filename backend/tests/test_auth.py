"""Registration, login and the token-guarded identity endpoint."""

from fastapi.testclient import TestClient


def test_register_creates_a_user_with_the_default_role(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register", json={"email": "Asha@Example.com", "password": "correct horse battery"}
    )

    assert response.status_code == 201
    assert response.json() == {"status": "accepted"}

    # The account is real: it signs in, and it is the normalised address with the
    # default role. Read that from the account itself, not from the sign-up answer.
    token = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "correct horse battery"},
    ).json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["email"] == "asha@example.com"
    assert me["role"] == "user"


def test_registering_an_existing_address_looks_like_registering_a_new_one(
    client: TestClient,
) -> None:
    """The refusal that used to live here told anyone whether an address existed."""
    payload = {"email": "asha@example.com", "password": "correct horse battery"}
    client.post("/api/auth/register", json=payload)

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 201
    assert response.json() == {"status": "accepted"}


def test_register_rejects_a_password_shorter_than_fifteen_characters(client: TestClient) -> None:
    response = client.post("/api/auth/register", json={"email": "a@b.com", "password": "short"})

    assert response.status_code == 422


def test_login_returns_a_token_for_valid_credentials(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})

    response = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "asha@example.com"


def test_login_rejects_a_wrong_password(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})

    response = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong horse"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_me_requires_a_token(client: TestClient) -> None:
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_me_returns_the_signed_in_user(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["email"] == "asha@example.com"


def test_register_rejects_a_fourteen_character_password_and_accepts_fifteen(
    client: TestClient,
) -> None:
    """NIST SP 800-63B-4 sets fifteen characters as the floor for single-factor passwords."""
    too_short = client.post(
        "/api/auth/register", json={"email": "short@example.com", "password": "fourteen chars"}
    )
    just_enough = client.post(
        "/api/auth/register", json={"email": "ok@example.com", "password": "fifteen chars!!"}
    )

    assert too_short.status_code == 422
    assert just_enough.status_code == 201
