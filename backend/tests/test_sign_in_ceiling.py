"""A ceiling on consecutive failed sign-ins, and a way back that is not a lockout."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services import account_guard, mail

PASSWORD = "correct horse battery"
EMAIL = "asha@example.com"
WRONG = "this is not the password"


@pytest.fixture
def mailbox():
    recorder = mail.RecordingMailer()
    mail.set_mailer(recorder)
    yield recorder
    mail.set_mailer(mail.LoggingMailer())


@pytest.fixture
def rotating_callers(monkeypatch):
    """Let a test spend several callers' budgets, so the account can reach the ceiling."""
    from app.core import rate_limit

    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


def _register(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})


def _fail(client: TestClient, times: int, *, start: int = 10) -> list[int]:
    """Fail a sign-in `times` over, spreading the attempts across caller addresses."""
    return [
        client.post(
            "/api/auth/login",
            json={"email": EMAIL, "password": WRONG},
            headers={"X-Forwarded-For": f"203.0.113.{start + index // 40}"},
        ).status_code
        for index in range(times)
    ]


def test_the_hundredth_failure_locks_the_authenticator(
    client: TestClient, db_session: Session, mailbox, rotating_callers
) -> None:
    """NIST's ceiling is 100 consecutive failures on one account."""
    _register(client)

    assert set(_fail(client, account_guard.CEILING)) == {401}

    from app.repositories import user_repository

    user = user_repository.get_by_email(db_session, EMAIL)
    db_session.refresh(user)
    assert user.mfa_locked_at is not None
    assert len(mailbox.sent) == 1


def test_a_locked_account_says_so_to_the_person_with_the_right_password(
    client: TestClient, db_session: Session, mailbox, rotating_callers, monkeypatch
) -> None:
    """Not a silent lockout: the owner is told, and told what to do."""
    monkeypatch.setattr(account_guard, "CEILING", 3)
    _register(client)
    _fail(client, 3)

    response = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MFA_LOCKED"
    assert "reset" in response.json()["error"]["message"].lower()


def test_a_locked_account_still_looks_like_a_wrong_password_to_a_stranger(
    client: TestClient, db_session: Session, mailbox, rotating_callers, monkeypatch
) -> None:
    """The lock must not become a way to find out which addresses have accounts."""
    monkeypatch.setattr(account_guard, "CEILING", 3)
    _register(client)
    _fail(client, 3)

    response = client.post(
        "/api/auth/login",
        json={"email": EMAIL, "password": WRONG},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_a_successful_sign_in_clears_the_run(
    client: TestClient, db_session: Session, mailbox, rotating_callers, monkeypatch
) -> None:
    monkeypatch.setattr(account_guard, "CEILING", 4)
    _register(client)
    _fail(client, 3)
    assert client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200

    _fail(client, 3, start=20)

    from app.repositories import user_repository

    user = user_repository.get_by_email(db_session, EMAIL)
    db_session.refresh(user)
    assert user.mfa_locked_at is None


def test_a_reset_is_the_way_back(
    client: TestClient, db_session: Session, mailbox, rotating_callers, monkeypatch
) -> None:
    """Mailbox ownership opens the account again, and the old authenticator is gone."""
    monkeypatch.setattr(account_guard, "CEILING", 3)
    _register(client)
    _fail(client, 3)
    mailbox.sent.clear()

    client.post("/api/auth/password-reset/request", json={"email": EMAIL})
    token = mailbox.sent[-1].body.split("token=")[1].split()[0]
    client.post(
        "/api/auth/password-reset/confirm",
        json={"token": token, "password": "a brand new phrase entirely"},
    )

    from app.repositories import user_repository

    user = user_repository.get_by_email(db_session, EMAIL)
    db_session.refresh(user)
    assert user.mfa_locked_at is None
    assert user.totp_secret is None
    signed_in = client.post(
        "/api/auth/login", json={"email": EMAIL, "password": "a brand new phrase entirely"}
    )
    assert signed_in.status_code == 200
