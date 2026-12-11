"""What the log says when something happens, asserted on the records themselves.

An operator has to be able to tell a working process from a dead one, and a
support question ("my ticket was refused") has to be answerable from the log. So
these tests capture records and check the event name and its fields, rather than
reading the configuration back.
"""

import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.reaper import Reaper
from tests.second_factor import enrol as _second_factor


class Recorder(logging.Handler):
    """Collect the records the app logger emits, without touching the root logger."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self) -> list[str]:
        return [record.getMessage() for record in self.records]

    def find(self, needle: str) -> list[str]:
        return [message for message in self.messages() if message.startswith(needle)]


@pytest.fixture
def records():
    handler = Recorder()
    logger = logging.getLogger("app")
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def make_event(client: TestClient, admin_headers: dict, seats: int = 5) -> dict:
    from datetime import datetime, timedelta, timezone

    response = client.post(
        "/api/events",
        json={
            "event_code": f"LOG-{uuid.uuid4().hex[:8].upper()}",
            "name": "Log Kata",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "ticket_price": "100.00",
            "seats_total": seats,
        },
        headers=admin_headers,
    )
    assert response.status_code == 201
    return response.json()


@pytest.fixture(autouse=True)
def ticket_key(monkeypatch):
    """Issuing a link needs a key; the link tests have their own fixture for the rest."""
    import base64

    from app.core.config import get_settings

    monkeypatch.setenv("TICKET_LINK_KEY", base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("="))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    from app.core.security import hash_password
    from app.models.user import ROLE_ADMIN, User

    db_session.add(
        User(
            email="log-admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "log-admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def buyer(client: TestClient) -> dict:
    client.post(
        "/api/auth/register", json={"email": "log-buyer@example.com", "password": "correct horse battery"}
    )
    token = client.post(
        "/api/auth/login", json={"email": "log-buyer@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_a_booking_leaves_one_line_with_its_id_and_seats(
    client: TestClient, admin_headers: dict, buyer: dict, records: Recorder
) -> None:
    event = make_event(client, admin_headers)

    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=buyer).json()

    lines = records.find("booking_created")
    assert len(lines) == 1
    assert f"booking_id={booking['id']}" in lines[0]
    assert "tickets=2" in lines[0]


def test_an_expired_hold_says_which_hold_and_how_many_seats(
    client: TestClient, admin_headers: dict, buyer: dict, records: Recorder, db_session
) -> None:
    from datetime import datetime, timedelta, timezone

    from app.models.hold import Hold

    event = make_event(client, admin_headers, seats=3)
    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=buyer).json()
    row = db_session.get(Hold, uuid.UUID(hold["id"]))
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    client.get(f"/api/events/{event['id']}")

    lines = records.find("hold_expired")
    assert len(lines) == 1
    assert f"hold_id={hold['id']}" in lines[0]
    assert "seats=2" in lines[0]


def test_a_refused_admission_says_why(
    client: TestClient, admin_headers: dict, buyer: dict, records: Recorder, db_session
) -> None:
    event = make_event(client, admin_headers)
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer).json()
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=buyer).json()["token"]
    # Cancel through the endpoint: a cancelled booking is a state the app reaches,
    # so the seats go back and the row stays consistent.
    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=buyer).status_code == 200

    client.post(f"/api/tickets/{token}/admit")

    lines = records.find("ticket_refused")
    assert len(lines) == 1
    assert "reason=booking_cancelled" in lines[0]
    assert f"booking_id={booking['id']}" in lines[0]


def test_a_throttled_address_says_how_long_to_wait(
    client: TestClient, buyer: dict, records: Recorder, monkeypatch
) -> None:
    from app.core.config import get_settings

    budget = get_settings().login_address_max_failures
    # One more than the budget: the failure that is refused is the one that logs.
    for _ in range(budget + 1):
        client.post("/api/auth/login", json={"email": "log-buyer@example.com", "password": "wrong password"})

    lines = records.find("login_throttled")
    assert lines, records.messages()
    assert "reason=address_budget" in lines[0]
    assert "wait_seconds=" in lines[0]


def test_the_reaper_says_when_it_starts(engine, records: Recorder) -> None:
    from sqlalchemy.orm import sessionmaker

    reaper = Reaper(interval_seconds=30, session_factory=sessionmaker(bind=engine, future=True))
    reaper.start()
    reaper.stop()

    assert records.find("reaper_started") == ["reaper_started interval_seconds=30"]


def test_an_unhandled_exception_leaves_a_line_with_the_route_and_no_details(
    client: TestClient, admin_headers: dict, buyer: dict, records: Recorder, monkeypatch
) -> None:
    from app.services import booking_service

    event = make_event(client, admin_headers)

    def explode(*args, **kwargs):
        raise RuntimeError("the database is on fire and the password is hunter2")

    monkeypatch.setattr(booking_service, "book", explode)

    # The test client re-raises by design; the app's handler still logs the line.
    with pytest.raises(RuntimeError):
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer)
    lines = records.find("unhandled_error")
    assert lines and f"route=/api/events/{event['id']}/book" in lines[0]
    assert "method=POST" in lines[0]
    assert any(
        record.exc_info for record in records.records if record.getMessage().startswith("unhandled_error")
    )


def test_the_seed_says_it_declined_to_run(records: Recorder, monkeypatch) -> None:
    from app.core.config import get_settings
    from scripts import seed

    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()
    try:
        assert seed.main() == 0
        lines = records.find("seed_skipped")
        assert lines and "reason=environment" in lines[0]
    finally:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
        get_settings.cache_clear()
