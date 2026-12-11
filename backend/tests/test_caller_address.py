"""Who the app meters, and the one thing that must never happen: everyone in one bucket."""

import pytest
from fastapi.testclient import TestClient

from app.core import rate_limit

CALLER_A = "203.0.113.9"
CALLER_B = "198.51.100.7"


@pytest.fixture
def behind_a_proxy(monkeypatch):
    """The socket peer is a proxy in front of the app, as it is in production.

    The peer is trusted; the addresses in the header are judged the way they are
    in production, so a public address stays public.
    """
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


def _reset(client: TestClient, address: str | None, email: str):
    headers = {"X-Forwarded-For": address} if address else {}
    return client.post("/api/auth/password-reset/request", json={"email": email}, headers=headers)


def test_the_hop_the_proxy_appended_is_not_mistaken_for_the_client() -> None:
    # The proxy appends its own private address after the client's, which is the
    # shape that put every caller in one bucket: the rightmost hop was the proxy.
    trusted = lambda host: rate_limit.is_trusted_proxy(host)  # noqa: E731
    assert rate_limit.caller_key("10.0.0.5", f"{CALLER_A}, 10.0.0.7", trusted=trusted) == CALLER_A
    assert rate_limit.caller_key("10.0.0.5", CALLER_A, trusted=trusted) == CALLER_A


def test_a_forged_leftmost_hop_cannot_move_a_caller() -> None:
    trusted = lambda host: rate_limit.is_trusted_proxy(host)  # noqa: E731
    assert rate_limit.caller_key("10.0.0.5", f"1.2.3.4, {CALLER_A}", trusted=trusted) == CALLER_A


def test_an_unknowable_caller_gets_no_key_at_all() -> None:
    trusted = lambda host: True  # noqa: E731
    # A chain of nothing but proxies, and a request with no peer: both are
    # unknowable, and a placeholder would be one bucket for the whole internet.
    assert rate_limit.caller_key("10.0.0.5", None, trusted=trusted) is None
    assert rate_limit.caller_key("10.0.0.5", "10.0.0.7, 10.0.0.8", trusted=trusted) is None
    assert rate_limit.caller_key("", None, trusted=trusted) is None


def test_one_address_spending_its_budget_never_refuses_another(client: TestClient, behind_a_proxy) -> None:
    """The auditor's finding, as a test: two networks must not share a counter."""
    for index in range(11):
        spent = _reset(client, CALLER_A, f"a{index}@example.com")

    assert spent.status_code == 429
    assert _reset(client, CALLER_B, "b@example.com").status_code == 202


def test_a_caller_with_no_known_address_is_never_refused_on_someone_elses_budget(
    client: TestClient, behind_a_proxy
) -> None:
    for index in range(12):
        response = _reset(client, None, f"c{index}@example.com")
        assert response.status_code == 202, response.text


def test_the_budget_that_protects_a_person_is_per_address_written_to(
    client: TestClient, behind_a_proxy
) -> None:
    """Three messages to one inbox in fifteen minutes, whatever network they come from."""
    for _ in range(3):
        assert _reset(client, CALLER_A, "asha@example.com").status_code == 202

    refused = _reset(client, CALLER_B, "asha@example.com")

    assert refused.status_code == 429
    # A different inbox is untouched by that budget.
    assert _reset(client, CALLER_B, "someone@example.com").status_code == 202


def test_sign_up_is_budgeted_per_caller_and_never_per_address(
    client: TestClient, behind_a_proxy
) -> None:
    """A per-address budget here is an oracle: 429 for one address, 201 for another.

    Five tries at one address from one caller, then the same address from a second
    caller, which must be answered like any other sign-up. What protects the
    endpoint is the caller's own budget.
    """
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/register",
                json={"email": "asha@example.com", "password": "correct horse battery"},
                headers={"X-Forwarded-For": f"{CALLER_A}"},
            ).status_code
            == 201
        )

    from_a_second_caller = client.post(
        "/api/auth/register",
        json={"email": "asha@example.com", "password": "correct horse battery"},
        headers={"X-Forwarded-For": CALLER_B},
    )

    assert from_a_second_caller.status_code == 201
    assert from_a_second_caller.json() == {"status": "accepted"}
