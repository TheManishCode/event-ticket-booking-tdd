"""The demo accounts the README promises must actually work through the API."""

from fastapi.testclient import TestClient

from scripts import seed


def test_every_seeded_demo_account_can_register_and_sign_in(client: TestClient) -> None:
    for role, email, password in seed.demo_credentials():
        registered = client.post("/api/auth/register", json={"email": email, "password": password})
        assert registered.status_code == 201, f"{role} account {email} was rejected on registration"

        signed_in = client.post("/api/auth/login", json={"email": email, "password": password})
        assert signed_in.status_code == 200, f"{role} account {email} could not sign in"
        assert signed_in.json()["user"]["email"] == email
