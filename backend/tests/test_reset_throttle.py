"""The reset budget is one budget for one caller, whichever process answers.

The limiter counted in a dictionary in one process, so a host running two of them
handed one caller two budgets in no predictable order. These tests pin the budget
in the database, where every process sees the same one, and pin that a refusal
says nothing about whether the address has an account.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core import rate_limit
from app.core.shared_limits import SharedSlidingWindow

PASSWORD = "correct horse battery"
CALLER = "203.0.113.9"


@pytest.fixture(autouse=True)
def proxy_in_front(monkeypatch):
    """In a test the peer is `testclient`; on the host it is the proxy in front.

    Trusting it is what makes X-Forwarded-For name the caller, which is how the
    deployed host meters, so these tests exercise the same derivation it does.
    """
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


def request_reset(client: TestClient, email: str, ip: str = CALLER):
    return client.post(
        "/api/auth/password-reset/request",
        json={"email": email},
        headers={"X-Forwarded-For": ip},
    )


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_the_eleventh_request_from_one_caller_is_refused(client: TestClient) -> None:
    statuses = [request_reset(client, f"person{index}@example.com").status_code for index in range(11)]

    assert statuses[:10] == [202] * 10
    assert statuses[10] == 429

    refused = request_reset(client, "person-eleven@example.com")
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1


def test_another_caller_is_not_refused_by_the_first_callers_spending(client: TestClient) -> None:
    for index in range(10):
        assert request_reset(client, f"spend{index}@example.com").status_code == 202

    assert request_reset(client, "someone-else@example.com", ip="198.51.100.7").status_code == 202


def test_a_refusal_looks_the_same_whether_or_not_the_address_exists(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})

    known = [request_reset(client, "asha@example.com", ip="198.51.100.1").status_code for _ in range(4)]
    unknown = [request_reset(client, "nobody@example.com", ip="198.51.100.2").status_code for _ in range(4)]

    assert known == unknown == [202, 202, 202, 429]


def test_a_refused_request_sends_nothing(client: TestClient) -> None:
    collector = _Collector()
    logger = logging.getLogger("app.mail")
    logger.addHandler(collector)
    try:
        for index in range(10):
            request_reset(client, f"quiet{index}@example.com")
        collector.records.clear()
        assert request_reset(client, "quiet-extra@example.com").status_code == 429
    finally:
        logger.removeHandler(collector)

    assert collector.records == []


def test_every_request_records_which_caller_it_was_metered_as(client: TestClient) -> None:
    """A refusal that names its bucket is diagnosable; one that does not is a guess."""
    collector = _Collector()
    logger = logging.getLogger("app.auth")
    logger.addHandler(collector)
    try:
        request_reset(client, "logged@example.com")
    finally:
        logger.removeHandler(collector)

    line = next(record for record in collector.records if record.getMessage().startswith("reset_metered"))
    message = line.getMessage()
    assert "caller=reset:ip:203.0.113.9" in message
    assert "caller_spent=1" in message
    assert "address_spent=1" in message


def test_two_processes_share_one_budget(engine) -> None:
    """Ten requests between two limiters, not ten each: the budget lives in the table."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    first = SharedSlidingWindow("probe", seconds=lambda: 300.0, limit=lambda: 10)
    second = SharedSlidingWindow("probe", seconds=lambda: 300.0, limit=lambda: 10)

    allowed = 0
    for index in range(11):
        window = first if index % 2 == 0 else second
        session = factory()
        try:
            if window.hit(session, "one-caller") == 0:
                allowed += 1
            session.commit()
        finally:
            session.close()

    assert allowed == 10


def test_twenty_requests_at_once_spend_ten(engine) -> None:
    """Two requests arriving together must not both see room for the last one."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    window = SharedSlidingWindow("probe", seconds=lambda: 300.0, limit=lambda: 10)

    def one() -> int:
        session = factory()
        try:
            decision = window.hit(session, "racing-caller")
            session.commit()
            return decision
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=10) as pool:
        decisions = list(pool.map(lambda _: one(), range(20)))

    assert len([decision for decision in decisions if decision == 0]) == 10
