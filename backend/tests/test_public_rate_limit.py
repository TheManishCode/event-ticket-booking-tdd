"""The two public endpoints are a budget someone else can spend.

`/api/ask` does retrieval work per call and `/api/tickets/{token}` redeems a
credential, and neither needs a session. A per-address sliding window is the
cheap answer: it costs one dict lookup and it turns a free amplifier into a
metered one.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import rate_limit
from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor


@pytest.fixture
def clock(monkeypatch):
    """Drive the limiter's clock by hand so a window can pass in a test."""
    now = {"value": 1_000.0}
    for limiter in (rate_limit.login_limiter, rate_limit.public_limiter):
        monkeypatch.setattr(limiter, "_clock", lambda: now["value"])
    return now


@pytest.fixture(autouse=True)
def small_limit(monkeypatch):
    monkeypatch.setenv("PUBLIC_RATE_LIMIT_REQUESTS", "3")
    monkeypatch.setenv("PUBLIC_RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_ask_is_limited_per_address_and_says_when_to_come_back(client: TestClient, clock) -> None:
    for _ in range(3):
        assert (
            client.post("/api/ask", json={"question": "how long do you hold seats for?"}).status_code == 200
        )

    blocked = client.post("/api/ask", json={"question": "how long do you hold seats for?"})

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) >= 1


def test_the_window_reopens_after_it_passes(client: TestClient, db_session) -> None:
    for _ in range(3):
        client.post("/api/ask", json={"question": "how long do you hold seats for?"})
    assert client.post("/api/ask", json={"question": "how long do you hold seats for?"}).status_code == 429

    # The budget is counted from rows in the database now, so the rows are what
    # ages: moving them back past the window is what a minute of waiting does.
    db_session.execute(text("UPDATE rate_limit_hits SET hit_at = hit_at - interval '61 seconds'"))
    db_session.commit()

    assert client.post("/api/ask", json={"question": "how long do you hold seats for?"}).status_code == 200


def test_redeeming_a_ticket_link_is_limited_too(client: TestClient, clock, db_session) -> None:
    db_session.add(
        User(
            email="admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    event = client.post(
        "/api/events",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "event_code": "KATA-RL-1",
            "name": "Rate Night",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2030-03-01T18:30:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 5,
        },
    ).json()
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})
    user_token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    booking = client.post(
        f"/api/events/{event['id']}/book",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"tickets": 1},
    ).json()

    # Four bogus tokens: the first three are checked, the fourth is refused by the limit
    # before any decryption happens.
    codes = [client.get("/api/tickets/not-a-token").status_code for _ in range(4)]

    assert codes == [400, 400, 400, 429]
    assert booking["status"] == "confirmed"


def test_the_limit_is_counted_per_path_not_per_caller(client: TestClient, clock) -> None:
    for _ in range(3):
        client.post("/api/ask", json={"question": "how long do you hold seats for?"})

    # Spending the ask budget must not spend the redeem budget.
    assert client.get("/api/tickets/not-a-token").status_code == 400


def _peer_is_a_proxy(monkeypatch) -> None:
    """Trust the socket peer, as production does, and judge the hops normally."""
    real = rate_limit.is_trusted_proxy
    monkeypatch.setattr(
        rate_limit, "is_trusted_proxy", lambda host: True if host == "testclient" else real(host)
    )


def test_the_caller_is_the_forwarded_client_when_a_trusted_proxy_is_in_front() -> None:
    trusted = rate_limit.is_trusted_proxy  # the peer here is the proxy itself
    spoofed = "1.1.1.1, 203.0.113.9"

    # Walking in from the right skips the proxy's own hop and stops at the first
    # address that is not a proxy, so a forged leftmost value cannot move a caller
    # into someone else's budget.
    assert rate_limit.caller_key("10.0.0.5", spoofed, trusted=trusted) == "203.0.113.9"
    assert rate_limit.caller_key("10.0.0.5", "203.0.113.9", trusted=trusted) == "203.0.113.9"


def test_the_header_is_ignored_when_the_peer_is_not_a_trusted_proxy() -> None:
    untrusted = lambda host: False  # noqa: E731
    assert rate_limit.caller_key("203.0.113.5", "198.51.100.7", trusted=untrusted) == "203.0.113.5"


def test_a_proxy_with_no_client_header_has_no_caller_address() -> None:
    trusted = lambda host: True  # noqa: E731
    # The only address in sight is the proxy itself, which every caller behind it
    # shares. Metering on that is metering everybody as one person, so the honest
    # answer is that the caller cannot be told apart.
    assert rate_limit.caller_key("10.0.0.5", None, trusted=trusted) is None
    assert rate_limit.caller_key("10.0.0.5", "   ", trusted=trusted) is None
    assert rate_limit.caller_key("", "", trusted=trusted) is None


def test_a_peer_that_is_not_a_proxy_is_the_caller() -> None:
    untrusted = lambda host: False  # noqa: E731
    assert rate_limit.caller_key("203.0.113.5", None, trusted=untrusted) == "203.0.113.5"


def test_private_networks_are_trusted_by_default_and_public_ones_are_not() -> None:
    assert rate_limit.is_trusted_proxy("10.1.2.3") is True
    assert rate_limit.is_trusted_proxy("172.18.0.4") is True
    assert rate_limit.is_trusted_proxy("127.0.0.1") is True
    assert rate_limit.is_trusted_proxy("203.0.113.5") is False
    assert rate_limit.is_trusted_proxy("not-an-address") is False


def test_two_callers_behind_one_proxy_get_their_own_budgets(client: TestClient, clock, monkeypatch) -> None:
    _peer_is_a_proxy(monkeypatch)

    for _ in range(3):
        assert (
            client.post(
                "/api/ask",
                json={"question": "how long do you hold seats for?"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            ).status_code
            == 200
        )

    # The first caller is spent, the second is not: a shared bucket would refuse both.
    assert (
        client.post(
            "/api/ask",
            json={"question": "how long do you hold seats for?"},
            headers={"X-Forwarded-For": "203.0.113.9"},
        ).status_code
        == 429
    )
    assert (
        client.post(
            "/api/ask",
            json={"question": "how long do you hold seats for?"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        ).status_code
        == 200
    )


def test_redeeming_a_link_is_keyed_on_the_forwarded_client_too(
    client: TestClient, clock, monkeypatch
) -> None:
    _peer_is_a_proxy(monkeypatch)

    codes = [
        client.get("/api/tickets/not-a-token", headers={"X-Forwarded-For": "203.0.113.9"}).status_code
        for _ in range(4)
    ]

    assert codes == [400, 400, 400, 429]
    assert (
        client.get("/api/tickets/not-a-token", headers={"X-Forwarded-For": "203.0.113.10"}).status_code == 400
    )
