"""Guessing costs the guesser; the owner is never locked out or misled.

The auditor's report was that eleven wrong passwords were followed by the correct
password being refused for fourteen minutes, every refusal saying "Email or
password is incorrect". These tests pin what the code does instead: no account is
ever locked, an honest person is never told a correct password is wrong, and a
refusal caused by too many attempts says so and says for how long.
"""

import re

from fastapi.testclient import TestClient

from app.core.shared_limits import login_account_failures, login_address_failures

PASSWORD = "correct horse battery"
WRONG = "definitely not the password"


def sign_up(client: TestClient, email: str = "asha@example.com") -> None:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})


def attempt(client: TestClient, email: str, password: str, ip: str = "203.0.113.9"):
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
    )


def test_eleven_wrong_passwords_do_not_lock_the_account(client: TestClient) -> None:
    """The count the auditor used: enough to be suspicious, not enough to be refused."""
    sign_up(client)

    for _ in range(11):
        response = attempt(client, "asha@example.com", WRONG)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
        assert "Retry-After" not in response.headers

    signed_in = attempt(client, "asha@example.com", PASSWORD)

    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["access_token"]


def test_a_correct_password_after_many_failures_against_the_account_still_signs_in(
    client: TestClient,
) -> None:
    """Forty failures against one account, then the owner arrives from elsewhere."""
    sign_up(client)
    for _ in range(40):
        attempt(client, "asha@example.com", WRONG, ip="203.0.113.10")

    signed_in = attempt(client, "asha@example.com", PASSWORD, ip="198.51.100.7")

    assert signed_in.status_code == 200, signed_in.text


def test_a_correct_password_is_never_reported_as_incorrect(client: TestClient) -> None:
    """The one that matters: 200 or a throttle, never "your password is wrong"."""
    sign_up(client)
    # Spend this address's budget, which is the only refusal left in the code.
    for _ in range(60):
        attempt(client, "nobody@example.com", WRONG, ip="203.0.113.11")

    response = attempt(client, "asha@example.com", PASSWORD, ip="203.0.113.11")

    assert response.status_code in (200, 429), response.text
    if response.status_code == 429:
        assert response.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"
    else:
        assert response.json()["access_token"]


def test_a_refusal_says_how_long_to_wait(client: TestClient) -> None:
    """A refusal caused by attempts names the wait, so nobody resets a good password."""
    sign_up(client)
    for _ in range(60):
        attempt(client, "nobody@example.com", WRONG, ip="203.0.113.12")

    refused = attempt(client, "asha@example.com", WRONG, ip="203.0.113.12")

    assert refused.status_code == 429
    wait = int(refused.headers["Retry-After"])
    assert wait >= 1
    message = refused.json()["error"]["message"]
    assert re.fullmatch(r"Too many attempts\. Try again in \d+ seconds?\.", message), message
    # The number in the sentence is the number in the header, not a rounded one.
    assert str(wait) in message


def test_the_account_itself_is_never_a_refusal_key(client: TestClient, db_session) -> None:
    """The account key drives a delay, never a refusal: that was the old lockout."""
    sign_up(client)
    for _ in range(12):
        attempt(client, "asha@example.com", WRONG, ip="203.0.113.13")

    assert login_account_failures.failures(db_session, "asha@example.com") > 0
    # No refusal bucket exists for the account at all: the count only drives a delay.
    assert login_account_failures.retry_after(db_session, "asha@example.com") == 0
    assert login_address_failures.retry_after(db_session, "203.0.113.13") == 0  # 12 of 50


def test_a_successful_sign_in_does_not_clear_the_callers_budget(
    client: TestClient, db_session, monkeypatch
) -> None:
    """One working account must not be a way to wipe the caller's own budget.

    Clearing the address typed on success is right, so a person's typos do not
    follow them. Clearing the caller would let anyone with one account sign in,
    reset their own counter, and go on guessing other accounts for ever.
    """
    from app.core import rate_limit

    # The test client's peer is its own name, so it has to be the trusted proxy
    # for the forwarded header to be the caller, as it is in the other key tests.
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )
    sign_up(client)
    caller = {"X-Forwarded-For": "203.0.113.29"}
    for _ in range(3):
        client.post(
            "/api/auth/login",
            json={"email": "asha@example.com", "password": WRONG},
            headers=caller,
        )
    assert login_address_failures.failures(db_session, "203.0.113.29") == 3

    signed_in = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": PASSWORD},
        headers=caller,
    )
    assert signed_in.status_code == 200

    assert login_address_failures.failures(db_session, "203.0.113.29") == 3
    # The address typed is cleared, which is the half that should be.
    assert login_account_failures.failures(db_session, "asha@example.com") == 0


def test_the_fiftieth_failure_is_answered_and_the_fifty_first_is_refused(
    client: TestClient, monkeypatch
) -> None:
    """The number in the setting is the number of guesses a caller gets.

    Reading the budget before counting the failure is what makes that true. The
    other order answers the fiftieth with a 429, which is one guess fewer than
    the setting says and one more than nothing.
    """
    from app.core import rate_limit
    from app.core.config import get_settings

    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )
    limit = get_settings().login_address_max_failures
    caller = {"X-Forwarded-For": "203.0.113.31"}

    statuses = [
        client.post(
            "/api/auth/login",
            json={"email": f"nobody{index}@example.com", "password": WRONG},
            headers=caller,
        ).status_code
        for index in range(limit)
    ]
    assert set(statuses) == {401}, f"every one of the {limit} should have been answered"

    refused = client.post(
        "/api/auth/login",
        json={"email": "one-more@example.com", "password": WRONG},
        headers=caller,
    )
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1
