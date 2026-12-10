"""Signing up must not tell anyone whether an address has an account here."""

import pytest
from fastapi.testclient import TestClient

from app.services import mail


@pytest.fixture
def mailbox():
    """Keep the messages instead of logging them."""
    recorder = mail.RecordingMailer()
    mail.set_mailer(recorder)
    yield recorder
    mail.set_mailer(mail.LoggingMailer())


NEW = {"email": "new@example.com", "password": "correct horse battery"}
EXISTING = {"email": "asha@example.com", "password": "correct horse battery"}


def test_an_existing_address_answers_exactly_as_a_new_one_does(
    client: TestClient, mailbox
) -> None:
    client.post("/api/auth/register", json=EXISTING)

    fresh = client.post("/api/auth/register", json=NEW)
    taken = client.post("/api/auth/register", json=EXISTING)

    assert fresh.status_code == taken.status_code == 201
    assert set(fresh.json()) == set(taken.json()) == {"id", "email", "role", "mfa_enabled"}
    assert "error" not in taken.json()


def test_the_owner_is_told_and_nobody_else_is(client: TestClient, mailbox) -> None:
    client.post("/api/auth/register", json=EXISTING)
    mailbox.sent.clear()

    client.post("/api/auth/register", json=EXISTING)

    assert [message.to for message in mailbox.sent] == ["asha@example.com"]
    body = mailbox.sent[0].body.lower()
    assert "already have one" in body
    assert "nothing has changed" in body
    # The message must not carry a password, a token or a link that signs anyone in.
    assert "password is the one you set" in body
    assert "http" not in body


def test_a_new_address_gets_no_such_message(client: TestClient, mailbox) -> None:
    client.post("/api/auth/register", json=NEW)

    assert mailbox.sent == []


def test_an_attempt_against_a_known_address_does_not_change_its_password(
    client: TestClient, mailbox
) -> None:
    client.post("/api/auth/register", json=EXISTING)

    client.post(
        "/api/auth/register", json={"email": "asha@example.com", "password": "a different password"}
    )

    assert client.post("/api/auth/login", json=EXISTING).status_code == 200
    refused = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "a different password"}
    )
    assert refused.status_code == 401


def test_the_answer_does_not_depend_on_the_case_of_the_address(
    client: TestClient, mailbox
) -> None:
    client.post("/api/auth/register", json=EXISTING)

    mixed = client.post(
        "/api/auth/register", json={"email": "ASHA@Example.com", "password": "correct horse battery"}
    )

    assert mixed.status_code == 201
    assert [message.to for message in mailbox.sent] == ["asha@example.com"]


def test_both_paths_do_the_same_expensive_work(client: TestClient, mailbox, monkeypatch) -> None:
    """A stopwatch must not be able to tell the two answers apart either."""
    from app.services import auth_service

    calls: list[str] = []
    real = auth_service.hash_password

    def counting(password: str) -> str:
        calls.append(password)
        return real(password)

    monkeypatch.setattr(auth_service, "hash_password", counting)
    client.post("/api/auth/register", json=EXISTING)
    fresh_calls = len(calls)
    client.post("/api/auth/register", json=EXISTING)

    assert fresh_calls == 1, "a new account hashes its password once"
    assert len(calls) == 2, "an existing address does the same work and discards it"
