"""Hold-then-confirm reservations, behind a flag that is off by default.

The assessed behaviour is untouched when the flag is off: a hold endpoint that
does not exist cannot change a booking. These tests pin the flag boundary first,
then the hold lifecycle.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services import hold_service
from tests.second_factor import enrol as _second_factor


def headers(client: TestClient, email: str = "asha@example.com") -> dict:
    client.post("/api/auth/register", json={"email": email, "password": "correct horse battery"})
    token = client.post("/api/auth/login", json={"email": email, "password": "correct horse battery"}).json()[
        "access_token"
    ]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    from app.core.security import hash_password
    from app.models.user import ROLE_ADMIN, User

    user = User(
        email="admin@example.com", password_hash=hash_password("admin password phrase"), role=ROLE_ADMIN
    )
    db_session.add(user)
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


def make_event(client: TestClient, admin_headers: dict, seats: int = 10) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"HOLD-{uuid.uuid4().hex[:8].upper()}",
            "name": "Hold Kata",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "ticket_price": "500.00",
            "seats_total": seats,
        },
        headers=admin_headers,
    )
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def hold_client(monkeypatch, db_session):
    """An app built with the flag on, sharing the test database session."""
    from app.core.db import get_session
    from app.main import create_app

    monkeypatch.setenv("HOLD_ENABLED", "true")
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


# --- the flag -------------------------------------------------------------


def test_holds_are_not_offered_when_the_flag_is_off(
    client: TestClient, admin_headers: dict, db_session, monkeypatch
) -> None:
    """Holds are on by default now; the switch still has to work for anyone who wants it off."""
    from app.core.db import get_session
    from app.main import create_app

    monkeypatch.setenv("HOLD_ENABLED", "false")
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as off_client:
        event = make_event(off_client, admin_headers)
        user_headers = headers(off_client)
        response = off_client.post(
            f"/api/events/{event['id']}/hold", json={"tickets": 1}, headers=user_headers
        )
    app.dependency_overrides.clear()
    get_settings.cache_clear()

    assert response.status_code == 404


# --- the lifecycle --------------------------------------------------------


def test_a_hold_reserves_seats_and_reports_its_expiry(hold_client: TestClient, admin_headers: dict) -> None:
    event = make_event(hold_client, admin_headers, seats=5)
    user_headers = headers(hold_client)

    response = hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=user_headers)

    assert response.status_code == 201
    body = response.json()
    assert body["tickets"] == 2
    assert body["status"] == "held"
    assert body["expires_at"]
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 3


def test_confirming_a_hold_creates_the_booking_at_the_price_shown(
    hold_client: TestClient, admin_headers: dict
) -> None:
    event = make_event(hold_client, admin_headers, seats=5)
    user_headers = headers(hold_client)
    hold = hold_client.post(
        f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=user_headers
    ).json()

    confirmed = hold_client.post(f"/api/holds/{hold['id']}/confirm", headers=user_headers)

    assert confirmed.status_code == 201
    booking = confirmed.json()
    assert booking["tickets"] == 2
    assert booking["total_price"] == "1000.00"
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 3


def test_releasing_a_hold_returns_the_seats(hold_client: TestClient, admin_headers: dict) -> None:
    event = make_event(hold_client, admin_headers, seats=5)
    user_headers = headers(hold_client)
    hold = hold_client.post(
        f"/api/events/{event['id']}/hold", json={"tickets": 3}, headers=user_headers
    ).json()

    released = hold_client.post(f"/api/holds/{hold['id']}/release", headers=user_headers)

    assert released.status_code == 200
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 5


def test_an_expired_hold_returns_its_seats_and_cannot_be_confirmed(
    hold_client: TestClient, admin_headers: dict, monkeypatch
) -> None:
    event = make_event(hold_client, admin_headers, seats=5)
    user_headers = headers(hold_client)
    monkeypatch.setenv("HOLD_TTL_MINUTES", "0")
    get_settings.cache_clear()
    hold = hold_client.post(
        f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=user_headers
    ).json()

    monkeypatch.setenv("HOLD_TTL_MINUTES", "10")
    get_settings.cache_clear()
    confirmed = hold_client.post(f"/api/holds/{hold['id']}/confirm", headers=user_headers)
    hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 1}, headers=user_headers)

    assert confirmed.status_code == 409
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 4


def test_a_hold_belongs_to_the_user_who_made_it(hold_client: TestClient, admin_headers: dict) -> None:
    event = make_event(hold_client, admin_headers, seats=5)
    owner = headers(hold_client, "owner@example.com")
    other = headers(hold_client, "other@example.com")
    hold = hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 1}, headers=owner).json()

    assert hold_client.post(f"/api/holds/{hold['id']}/confirm", headers=other).status_code == 404


def test_a_hold_cannot_exceed_the_seats_left(hold_client: TestClient, admin_headers: dict) -> None:
    event = make_event(hold_client, admin_headers, seats=2)
    user_headers = headers(hold_client)

    response = hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 3}, headers=user_headers)

    assert response.status_code == 409


def test_the_reaper_expires_stale_holds(hold_client: TestClient, admin_headers: dict, db_session) -> None:
    event = make_event(hold_client, admin_headers, seats=4)
    user_headers = headers(hold_client)
    hold = hold_client.post(
        f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=user_headers
    ).json()

    expired = hold_service.reap_expired(db_session, now=datetime.now(timezone.utc) + timedelta(hours=1))

    assert expired == 1
    db_session.expire_all()
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 4
    assert hold_client.get(f"/api/holds/{hold['id']}", headers=user_headers).json()["status"] == "expired"


def test_a_hold_keeps_the_last_seat_from_another_buyer_until_it_expires(
    hold_client: TestClient, admin_headers: dict, db_session
) -> None:
    """The case a real customer hits: someone else is checking out the last seat."""
    from app.models.hold import STATUS_HELD, Hold

    event = make_event(hold_client, admin_headers, seats=1)
    first = headers(hold_client, "first@example.com")
    second = headers(hold_client, "second@example.com")

    held = hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 1}, headers=first)
    assert held.status_code == 201

    # The second buyer cannot buy the seat, and cannot hold it either.
    refused = hold_client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=second)
    assert refused.status_code == 409
    body = refused.json()
    assert body["error"]["code"] == "INSUFFICIENT_SEATS"
    assert body["error"]["message"] == "This event is sold out."
    assert (
        hold_client.post(f"/api/events/{event['id']}/hold", json={"tickets": 1}, headers=second).status_code
        == 409
    )
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 0

    # Time passes, nobody confirms, and the next attempt finds the seat back.
    row = db_session.get(Hold, uuid.UUID(held.json()["id"]))
    assert row is not None and row.status == STATUS_HELD
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()

    won = hold_client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=second)
    assert won.status_code == 201
    assert hold_client.get(f"/api/events/{event['id']}").json()["seats_available"] == 0
    assert hold_client.get(f"/api/holds/{held.json()['id']}", headers=first).json()["status"] == "expired"
