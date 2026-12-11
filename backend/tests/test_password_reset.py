"""Resetting a password: the same answer for every address, one use, short life."""

import pytest
from fastapi.testclient import TestClient

from app.services import mail

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a completely different one"


@pytest.fixture
def mailbox():
    recorder = mail.RecordingMailer()
    mail.set_mailer(recorder)
    yield recorder
    mail.set_mailer(mail.LoggingMailer())


def _registered(client: TestClient, email: str = "asha@example.com") -> str:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    return email


def _token(mailbox) -> str:
    """The token out of the link the owner was sent."""
    body = mailbox.sent[-1].body
    return body.split("token=")[1].split()[0]


def test_both_answers_are_held_to_the_same_floor(client: TestClient, mailbox, monkeypatch) -> None:
    """A stopwatch must not be able to tell the two paths apart."""
    from app.core.config import get_settings
    from app.routers import auth as auth_router

    slept: list[float] = []
    monkeypatch.setattr(auth_router, "_sleep", lambda seconds: slept.append(seconds))
    # Two requests, each reading the clock once at the start and once when it pads.
    ticks = iter([100.0, 100.05, 100.0, 100.30])
    monkeypatch.setattr(auth_router, "_clock", lambda: next(ticks))
    _registered(client)

    client.post("/api/auth/password-reset/request", json={"email": "asha@example.com"})
    client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})

    floor = get_settings().auth_response_floor_ms / 1000
    assert slept[0] == pytest.approx(floor - 0.05)
    assert slept[1] == pytest.approx(floor - 0.30)


def test_an_unknown_address_gets_the_same_answer_and_no_mail(client: TestClient, mailbox) -> None:
    _registered(client)
    mailbox.sent.clear()

    known = client.post("/api/auth/password-reset/request", json={"email": "asha@example.com"})
    unknown = client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json() == {"status": "accepted"}
    assert [message.to for message in mailbox.sent] == ["asha@example.com"]


def test_the_owner_gets_a_link_and_can_set_a_new_password(client: TestClient, mailbox) -> None:
    email = _registered(client)

    client.post("/api/auth/password-reset/request", json={"email": email})
    message = mailbox.sent[-1]
    assert message.to == email
    assert "reset?token=" in message.body

    confirmed = client.post(
        "/api/auth/password-reset/confirm", json={"token": _token(mailbox), "password": NEW_PASSWORD}
    )

    assert confirmed.status_code == 204
    assert client.post("/api/auth/login", json={"email": email, "password": NEW_PASSWORD}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401


def test_a_link_works_once(client: TestClient, mailbox) -> None:
    email = _registered(client)
    client.post("/api/auth/password-reset/request", json={"email": email})
    token = _token(mailbox)

    first = client.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PASSWORD})
    second = client.post("/api/auth/password-reset/confirm", json={"token": token, "password": PASSWORD})

    assert first.status_code == 204
    assert second.status_code == 401
    assert second.json()["error"]["code"] == "RESET_INVALID"


def test_an_expired_link_is_refused(client: TestClient, mailbox, db_session) -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.models.password_reset import PasswordReset

    email = _registered(client)
    client.post("/api/auth/password-reset/request", json={"email": email})
    token = _token(mailbox)
    row = db_session.scalars(select(PasswordReset)).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    refused = client.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PASSWORD})

    assert refused.status_code == 401
    assert refused.json()["error"]["code"] == "RESET_INVALID"


def test_a_made_up_token_is_refused(client: TestClient, mailbox) -> None:
    _registered(client)

    refused = client.post(
        "/api/auth/password-reset/confirm", json={"token": "not-a-token", "password": NEW_PASSWORD}
    )

    assert refused.status_code == 401


def test_a_reset_ends_every_session_the_account_had(client: TestClient, mailbox) -> None:
    """A password reset is the one moment to assume the old password was the problem."""
    email = _registered(client)
    signed_in = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()
    captured = signed_in["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {captured}"}).status_code == 200

    client.post("/api/auth/password-reset/request", json={"email": email})
    client.post("/api/auth/password-reset/confirm", json={"token": _token(mailbox), "password": NEW_PASSWORD})

    after = client.get("/api/auth/me", headers={"Authorization": f"Bearer {captured}"})
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "SESSION_REVOKED"


def test_a_short_new_password_is_refused(client: TestClient, mailbox) -> None:
    email = _registered(client)
    client.post("/api/auth/password-reset/request", json={"email": email})

    refused = client.post("/api/auth/password-reset/confirm", json={"token": _token(mailbox), "password": "short"})

    assert refused.status_code == 422
    assert "password" in refused.json()["error"]["details"]["fields"]


def test_an_expired_link_is_dropped_when_a_new_one_is_minted(db_session) -> None:
    """Every reset for a real address adds a row, and nothing removed the old ones."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.core.security import hash_password
    from app.models.password_reset import PasswordReset
    from app.models.user import User
    from app.services import password_reset_service

    user = User(email="asha@example.com", password_hash=hash_password("correct horse battery"))
    db_session.add(user)
    db_session.commit()
    db_session.add(
        PasswordReset(
            user_id=user.id,
            token_hash="a" * 64,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db_session.commit()

    password_reset_service.request(db_session, email="asha@example.com")

    remaining = db_session.scalars(select(PasswordReset)).all()
    assert len(remaining) == 1
    assert db_session.scalar(select(func.count()).select_from(PasswordReset)) == 1
