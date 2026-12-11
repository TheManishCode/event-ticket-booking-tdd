"""Two-step sign-in: a stolen password is not enough, and a lost phone is survivable."""

import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core import totp
from app.core.config import get_settings
from app.services import mail

PASSWORD = "correct horse battery"
EMAIL = "asha@example.com"


@pytest.fixture
def mailbox():
    recorder = mail.RecordingMailer()
    mail.set_mailer(recorder)
    yield recorder
    mail.set_mailer(mail.LoggingMailer())


@pytest.fixture(autouse=True)
def no_mfa_pause(monkeypatch):
    from app.services import mfa_service

    monkeypatch.setattr(mfa_service, "_pause", lambda seconds: None)


def _signed_in(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    body = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def _code(secret: str, *, step: int = 0) -> str:
    """A code for a step relative to now, so a test can leave the current one spent."""
    return totp.code_for(secret, totp.counter_at() + step)


def _enrol(client: TestClient, headers: dict, *, step: int = 0) -> tuple[str, list[str]]:
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    enabled = client.post("/api/auth/mfa/enable", headers=headers, json={"code": _code(secret, step=step)})
    assert enabled.status_code == 200, enabled.text
    return secret, enabled.json()["recovery_codes"]


def _receipt(client: TestClient) -> str:
    """Sign in with the password alone and take the receipt it buys."""
    body = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    assert body["mfa_required"] is True, body
    return body["challenge_token"]


def test_setup_hands_over_ten_recovery_codes_and_turns_it_on(client: TestClient) -> None:
    headers = _signed_in(client)

    setup = client.post("/api/auth/mfa/setup", headers=headers).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/Kata%3Aasha%40example.com?")
    assert setup["secret"] in setup["otpauth_uri"]

    enabled = client.post("/api/auth/mfa/enable", headers=headers, json={"code": _code(setup["secret"])})
    assert enabled.status_code == 200, enabled.text
    codes = enabled.json()["recovery_codes"]

    assert len(codes) == 10
    assert len(set(codes)) == 10
    assert all(len(code) == 11 and code[5] == "-" for code in codes)
    assert client.get("/api/auth/me", headers=headers).json()["mfa_enabled"] is True
    assert client.get("/api/auth/mfa/recovery-codes", headers=headers).json() == {"remaining": 10}


def test_a_wrong_code_does_not_turn_it_on(client: TestClient) -> None:
    headers = _signed_in(client)
    client.post("/api/auth/mfa/setup", headers=headers)

    refused = client.post("/api/auth/mfa/enable", headers=headers, json={"code": "000000"})

    assert refused.status_code == 401
    assert refused.json()["error"]["code"] == "MFA_CODE_INVALID"
    assert client.get("/api/auth/me", headers=headers).json()["mfa_enabled"] is False
    # And the account is still usable the ordinary way, because a half-finished
    # enrolment must never be able to lock somebody out.
    body = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    assert "access_token" in body


def test_the_password_alone_buys_a_receipt_and_no_session(client: TestClient) -> None:
    headers = _signed_in(client)
    _enrol(client, headers)

    response = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})

    body = response.json()
    assert body["mfa_required"] is True
    assert body["challenge_token"]
    assert "access_token" not in body
    # No refresh cookie either: nothing about this response is a session.
    assert get_settings().refresh_cookie_name not in response.cookies


def test_a_code_from_the_app_finishes_the_sign_in(client: TestClient) -> None:
    headers = _signed_in(client)
    secret, _ = _enrol(client, headers)
    receipt = _receipt(client)

    response = client.post("/api/auth/mfa/challenge", json={"challenge_token": receipt, "code": _code(secret, step=1)})

    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_a_code_that_has_been_used_is_refused_the_second_time(client: TestClient) -> None:
    headers = _signed_in(client)
    secret, _ = _enrol(client, headers)
    first = _receipt(client)
    second = _receipt(client)

    spent = client.post("/api/auth/mfa/challenge", json={"challenge_token": first, "code": _code(secret, step=1)})
    replayed = client.post("/api/auth/mfa/challenge", json={"challenge_token": second, "code": _code(secret, step=1)})

    assert spent.status_code == 200
    assert replayed.status_code == 401
    assert replayed.json()["error"]["code"] == "MFA_CODE_INVALID"


def test_a_recovery_code_signs_in_once_and_then_is_gone(client: TestClient) -> None:
    headers = _signed_in(client)
    _, codes = _enrol(client, headers)

    used = client.post("/api/auth/mfa/challenge", json={"challenge_token": _receipt(client), "code": codes[0]})
    assert used.status_code == 200, used.text
    assert client.get("/api/auth/mfa/recovery-codes", headers=headers).json() == {"remaining": 9}

    again = client.post("/api/auth/mfa/challenge", json={"challenge_token": _receipt(client), "code": codes[0]})
    assert again.status_code == 401


def test_recovery_codes_are_never_readable_after_the_one_time(client: TestClient) -> None:
    headers = _signed_in(client)
    _enrol(client, headers)

    listing = client.get("/api/auth/mfa/recovery-codes", headers=headers)

    assert listing.json() == {"remaining": 10}
    assert "recovery_codes" not in listing.text


def test_rotating_the_codes_retires_the_old_set(client: TestClient) -> None:
    headers = _signed_in(client)
    secret, old_codes = _enrol(client, headers)

    rotated = client.post("/api/auth/mfa/recovery-codes", headers=headers, json={"code": _code(secret, step=1)})

    assert rotated.status_code == 200, rotated.text
    new_codes = rotated.json()["recovery_codes"]
    assert set(new_codes).isdisjoint(old_codes)
    assert client.post("/api/auth/mfa/challenge", json={"challenge_token": _receipt(client), "code": old_codes[0]}).status_code == 401
    assert client.post("/api/auth/mfa/challenge", json={"challenge_token": _receipt(client), "code": new_codes[0]}).status_code == 200


def test_a_wrong_password_is_refused_as_a_password(client: TestClient) -> None:
    headers = _signed_in(client)
    _enrol(client, headers)

    refused = client.post("/api/auth/mfa/disable", headers=headers, json={"password": "not the password"})

    assert refused.status_code == 401
    message = refused.json()["error"]["message"]
    assert refused.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert "password" in message.lower()
    assert "code" not in message.lower()


def test_a_password_reset_does_not_turn_two_step_off(client: TestClient, mailbox) -> None:
    """The enrolment page promises a reset is not a way in. This is that promise."""
    headers = _signed_in(client)
    _enrol(client, headers)

    client.post("/api/auth/password-reset/request", json={"email": EMAIL})
    token = mailbox.sent[-1].body.split("token=")[1].split()[0]
    client.post(
        "/api/auth/password-reset/confirm",
        json={"token": token, "password": "a completely different one"},
    )

    body = client.post(
        "/api/auth/login", json={"email": EMAIL, "password": "a completely different one"}
    ).json()
    assert body["mfa_required"] is True
    assert "access_token" not in body


def test_turning_it_off_needs_the_password(client: TestClient) -> None:
    headers = _signed_in(client)
    _enrol(client, headers)

    wrong = client.post("/api/auth/mfa/disable", headers=headers, json={"password": "not the password"})
    assert wrong.status_code == 401
    assert client.get("/api/auth/me", headers=headers).json()["mfa_enabled"] is True

    right = client.post("/api/auth/mfa/disable", headers=headers, json={"password": PASSWORD})
    assert right.status_code == 204
    assert client.get("/api/auth/me", headers=headers).json()["mfa_enabled"] is False
    assert client.get("/api/auth/mfa/recovery-codes", headers=headers).json() == {"remaining": 0}
    assert "access_token" in client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()


def test_a_receipt_expires(client: TestClient) -> None:
    headers = _signed_in(client)
    secret, _ = _enrol(client, headers)
    settings = get_settings()
    stale = jwt.encode(
        {
            "sub": _user_id(client, headers),
            "type": "mfa_challenge",
            "iat": int(time.time()) - 600,
            "exp": int(time.time()) - 1,
            "jti": "x",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = client.post("/api/auth/mfa/challenge", json={"challenge_token": stale, "code": _code(secret, step=1)})

    assert response.status_code == 401


def test_a_reset_ends_a_receipt_issued_before_it(client: TestClient, mailbox) -> None:
    headers = _signed_in(client)
    secret, _ = _enrol(client, headers)
    receipt = _receipt(client)

    client.post("/api/auth/password-reset/request", json={"email": EMAIL})
    token = mailbox.sent[-1].body.split("token=")[1].split()[0]
    assert client.post("/api/auth/password-reset/confirm", json={"token": token, "password": "a completely different one"}).status_code == 204

    response = client.post("/api/auth/mfa/challenge", json={"challenge_token": receipt, "code": _code(secret, step=1)})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "MFA_CHALLENGE_INVALID"


def test_a_receipt_is_not_an_access_token(client: TestClient) -> None:
    headers = _signed_in(client)
    _enrol(client, headers)
    receipt = _receipt(client)

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {receipt}"})

    assert response.status_code == 401


def test_setup_needs_a_signed_in_user(client: TestClient) -> None:
    assert client.post("/api/auth/mfa/setup").status_code == 401


def _user_id(client: TestClient, headers: dict) -> str:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _wrong_code(secret: str, *, step: int = 1) -> str:
    """A code that is certainly not valid now: the next step's code, moved by one."""
    return str((int(_code(secret, step=step)) + 1) % 1_000_000).zfill(6)


def test_ten_wrong_codes_kill_the_receipt(client: TestClient) -> None:
    """The delay alone costs seconds a guess; ten of them end the receipt.

    Without this, one five-minute receipt survives unlimited wrong guesses at
    three seconds each, which is about twenty-nine thousand a day against a
    six-digit code.
    """
    headers = _signed_in(client)
    secret, _ = _enrol(client, headers)
    receipt = _receipt(client)
    for _ in range(10):
        wrong = client.post(
            "/api/auth/mfa/challenge",
            json={"challenge_token": receipt, "code": _wrong_code(secret)},
        )
        assert wrong.status_code == 401, wrong.text

    # The right code cannot finish this receipt any more.
    refused = client.post(
        "/api/auth/mfa/challenge",
        json={"challenge_token": receipt, "code": _code(secret, step=1)},
    )
    assert refused.status_code == 401, refused.text

    # Signing in again buys a fresh receipt, and that one works.
    fresh = _receipt(client)
    # step=1 is the code the dead receipt never got to spend, so it is still
    # unspent, and the new receipt is a new key.
    accepted = client.post(
        "/api/auth/mfa/challenge", json={"challenge_token": fresh, "code": _code(secret, step=1)}
    )
    assert accepted.status_code == 200, accepted.text
