"""Enrol a second factor for a test's administrator, the way a real one would.

The admin routes need a session that proved a second factor, so a test that wants
to use them has to get there honestly: set one up and confirm a code. Doing it
here keeps each test file's own fixture readable and stops the enrolment from
drifting from what the app actually requires.
"""

from fastapi.testclient import TestClient

from app.core.totp import code_for, counter_at


def enrol(client: TestClient, headers: dict) -> None:
    """Turn on an authenticator for the signed-in account, proving it with a code."""
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    client.post(
        "/api/auth/mfa/enable",
        headers=headers,
        json={"code": code_for(secret, counter_at())},
    )
