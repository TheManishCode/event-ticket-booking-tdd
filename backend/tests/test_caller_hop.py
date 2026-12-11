"""One caller must land in one bucket, whatever the proxy wrote in the header.

Proxies append what they have: a bare address, an address with a port, a
bracketed IPv6, or something that is not an address at all. Judging the raw text
splits one caller across buckets, which looks exactly like a working limit that
refuses at random. These tests pin the address that is actually used.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from app.core import rate_limit
from app.core.rate_limit import caller_key, normalise_hop
from app.routers import auth as auth_router

PASSWORD = "correct horse battery"
WRONG = "definitely not the password"


@pytest.fixture
def proxy_in_front(monkeypatch):
    """In a test the peer is `testclient`; on the host it is the proxy in front."""
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


@pytest.mark.parametrize(
    "hop, expected",
    [
        ("203.0.113.9", "203.0.113.9"),
        (" 203.0.113.9 ", "203.0.113.9"),
        ("203.0.113.9:5678", "203.0.113.9"),
        ("[2001:db8::1]:443", "2001:db8::1"),
        ("2001:db8::1", "2001:db8::1"),
        ("unknown", None),
        ("", None),
        ("[broken", None),
    ],
)
def test_a_hop_becomes_the_address_inside_it(hop: str, expected: str | None) -> None:
    assert normalise_hop(hop) == expected


def test_a_port_on_the_hop_does_not_make_a_second_caller() -> None:
    trusted = lambda host: host == "10.0.0.5"  # noqa: E731
    plain = caller_key("10.0.0.5", "203.0.113.9", trusted=trusted)
    with_port = caller_key("10.0.0.5", "203.0.113.9:5678", trusted=trusted)

    assert plain == with_port == "203.0.113.9"


def test_a_hop_that_is_not_an_address_is_skipped_not_used() -> None:
    trusted = lambda host: host == "10.0.0.5"  # noqa: E731

    assert caller_key("10.0.0.5", "203.0.113.9, not-an-address", trusted=trusted) == "203.0.113.9"


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_a_reset_with_no_derivable_caller_is_still_metered(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(auth_router, "_client_ip", lambda request: None)

    statuses = [
        client.post("/api/auth/password-reset/request", json={"email": f"nobody{i}@example.com"}).status_code
        for i in range(101)
    ]

    assert statuses[:100] == [202] * 100
    assert statuses[100] == 429


def test_a_login_with_no_derivable_caller_is_still_metered(client: TestClient, monkeypatch) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    monkeypatch.setattr(auth_router, "_client_ip", lambda request: None)

    # The budget is read before the failure is counted, so fifty failures are
    # answered and the fifty-first is the one refused.
    statuses = [
        client.post("/api/auth/login", json={"email": "asha@example.com", "password": WRONG}).status_code
        for _ in range(51)
    ]

    assert statuses[:50] == [401] * 50
    assert statuses[50] == 429


def test_the_log_line_carries_the_peer_the_header_and_the_key(client: TestClient, proxy_in_front) -> None:
    logger = logging.getLogger("app.auth")
    collector = _Collector()
    logger.addHandler(collector)
    try:
        client.post(
            "/api/auth/password-reset/request",
            json={"email": "logged@example.com"},
            headers={"X-Forwarded-For": "203.0.113.9:5678"},
        )
        client.post(
            "/api/auth/login",
            json={"email": "logged@example.com", "password": WRONG},
            headers={"X-Forwarded-For": "203.0.113.9:5678"},
        )
    finally:
        logger.removeHandler(collector)

    lines = [record.getMessage() for record in collector.records]
    reset = next(line for line in lines if line.startswith("reset_metered"))
    login = next(line for line in lines if line.startswith("login_metered"))

    assert "caller=reset:ip:203.0.113.9" in reset
    assert "peer=testclient" in reset
    assert "header=203.0.113.9:5678" in reset
    assert "caller=login:ip:203.0.113.9" in login
    assert "header=203.0.113.9:5678" in login
