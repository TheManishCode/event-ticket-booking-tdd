"""Every budget is one budget for one caller, counted where every process sees it.

A count in one process is a count per process, so a host with two workers handed
one caller two budgets in no predictable order. These tests pin the budgets in the
database, and pin that a refusal on sign-in says nothing about whether the address
has an account.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core import rate_limit
from app.core.shared_limits import SharedFailureCount

PASSWORD = "correct horse battery"
WRONG = "definitely not the password"
CALLER = "203.0.113.9"


@pytest.fixture(autouse=True)
def proxy_in_front(monkeypatch):
    """In a test the peer is `testclient`; on the host it is the proxy in front."""
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


def sign_up(client: TestClient, email: str = "asha@example.com") -> None:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})


def attempt(client: TestClient, email: str, ip: str = CALLER):
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": WRONG},
        headers={"X-Forwarded-For": ip},
    )


def test_a_refusal_on_sign_in_does_not_reveal_whether_the_address_exists(client: TestClient) -> None:
    sign_up(client)

    known = [attempt(client, "asha@example.com", ip="198.51.100.1").status_code for _ in range(51)]
    unknown = [attempt(client, "nobody@example.com", ip="198.51.100.2").status_code for _ in range(51)]

    assert known == unknown
    assert known[-1] == 429


def test_two_limiters_over_one_database_allow_the_budget_once(engine) -> None:
    """Two processes share one budget: ten between them, not ten each."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    first = SharedFailureCount("probe", seconds=lambda: 300.0, limit=lambda: 10)
    second = SharedFailureCount("probe", seconds=lambda: 300.0, limit=lambda: 10)

    allowed = 0
    for index in range(11):
        window = first if index % 2 == 0 else second
        session = factory()
        try:
            # The check comes first, exactly as the app does it: a request that is
            # refused does not spend a place in the window.
            if window.retry_after(session, "one-caller") == 0:
                window.record(session, "one-caller")
                allowed += 1
            session.commit()
        finally:
            session.close()

    assert allowed == 10


def test_twenty_failures_at_once_spend_ten(engine) -> None:
    """Failures arriving together cannot all slip under the last place in the window."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    window = SharedFailureCount("probe", seconds=lambda: 300.0, limit=lambda: 10)

    def one() -> int:
        session = factory()
        try:
            count = window.record(session, "racing-caller")
            session.commit()
            return count
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        counts = list(pool.map(lambda _: one(), range(20)))

    assert max(counts) == 20
    assert len([count for count in counts if count <= 10]) == 10


def test_a_sign_up_budget_is_shared_by_the_two_windows(client: TestClient) -> None:
    for index in range(10):
        created = client.post(
            "/api/auth/register",
            json={"email": f"person{index}@example.com", "password": PASSWORD},
            headers={"X-Forwarded-For": CALLER},
        )
        assert created.status_code == 201, created.text

    refused = client.post(
        "/api/auth/register",
        json={"email": "one-too-many@example.com", "password": PASSWORD},
        headers={"X-Forwarded-For": CALLER},
    )

    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1
