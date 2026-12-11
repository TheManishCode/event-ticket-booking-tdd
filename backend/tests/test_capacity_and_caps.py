"""Capacity that only ever grows on purpose, and limits on one account's appetite.

The bug these pin: returning a seat to availability also raised the event's
total, so every cancellation and every abandoned checkout permanently invented
capacity. The 240-seat seeded event read 247 after a few visits.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core import rate_limit
from app.core.security import hash_password
from app.models.hold import Hold
from app.models.user import ROLE_ADMIN, User
from app.services import hold_service
from tests.second_factor import enrol as _second_factor


def make_event(client: TestClient, admin_headers: dict, seats: int = 10, price: str = "500.00") -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"CAP-{uuid.uuid4().hex[:8].upper()}",
            "name": "Capacity Kata",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "ticket_price": price,
            "seats_total": seats,
        },
        headers=admin_headers,
    )
    assert response.status_code == 201
    return response.json()


def admin_headers(client: TestClient, db_session: Session) -> dict:
    user = User(
        email="capacity-admin@example.com",
        password_hash=hash_password("admin password phrase"),
        role=ROLE_ADMIN,
    )
    db_session.add(user)
    db_session.commit()
    token = client.post(
        "/api/auth/login",
        json={"email": "capacity-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


def user_headers(client: TestClient, email: str = "buyer@example.com") -> dict:
    client.post("/api/auth/register", json={"email": email, "password": "correct horse battery"})
    token = client.post("/api/auth/login", json={"email": email, "password": "correct horse battery"}).json()[
        "access_token"
    ]
    return {"Authorization": f"Bearer {token}"}


def seats_of(client: TestClient, event_id: str) -> tuple[int, int]:
    body = client.get(f"/api/events/{event_id}").json()
    return body["seats_total"], body["seats_available"]


def test_cancelling_a_booking_returns_the_seat_without_inventing_capacity(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=5)
    buyer = user_headers(client)

    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=buyer)
    assert booking.status_code == 201
    assert seats_of(client, event["id"]) == (5, 3)

    cancelled = client.post(f"/api/bookings/{booking.json()['id']}/cancel", headers=buyer)
    assert cancelled.status_code == 200
    assert seats_of(client, event["id"]) == (5, 5)


def test_an_expired_hold_returns_the_seat_without_inventing_capacity(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=5)
    buyer = user_headers(client)

    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=buyer)
    assert hold.status_code == 201
    assert seats_of(client, event["id"]) == (5, 3)

    row = db_session.get(Hold, uuid.UUID(hold.json()["id"]))
    assert row is not None
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    hold_service.reap_expired(db_session)

    assert seats_of(client, event["id"]) == (5, 5)


def test_releasing_a_hold_returns_the_seat_without_inventing_capacity(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=4)
    buyer = user_headers(client)
    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 3}, headers=buyer).json()

    assert client.post(f"/api/holds/{hold['id']}/release", headers=buyer).status_code == 200
    assert seats_of(client, event["id"]) == (4, 4)


def test_an_administrator_adding_seats_is_the_one_way_capacity_grows(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=5)

    added = client.post(f"/api/events/{event['id']}/add-seats", json={"seats": 3}, headers=admin)

    assert added.status_code == 200
    assert (added.json()["seats_total"], added.json()["seats_available"]) == (8, 8)


def test_one_account_cannot_book_past_the_per_event_ceiling(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=100)
    buyer = user_headers(client)

    assert (
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 20}, headers=buyer).status_code == 201
    )
    refused = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "ACCOUNT_TICKET_LIMIT"
    assert "up to 20 seats" in refused.json()["error"]["message"]
    # A different account is unaffected: the ceiling is per account, not per event.
    other = user_headers(client, "someone-else@example.com")
    assert (
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=other).status_code == 201
    )


def test_the_ceiling_counts_live_tickets_only(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=100)
    buyer = user_headers(client)
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 20}, headers=buyer).json()

    client.post(f"/api/bookings/{booking['id']}/cancel", headers=buyer)

    assert (
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer).status_code == 201
    )


def test_a_hold_counts_towards_the_ceiling(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=100)
    buyer = user_headers(client)

    assert (
        client.post(f"/api/events/{event['id']}/hold", json={"tickets": 20}, headers=buyer).status_code == 201
    )
    refused = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "ACCOUNT_TICKET_LIMIT"


def test_the_booking_endpoint_is_metered_per_caller(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=1)
    buyer = user_headers(client)
    limit = rate_limit.booking_limiter._limit()

    for _ in range(limit):
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer)
    refused = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer)

    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1


def test_one_caller_spending_the_booking_budget_does_not_spend_another_s(
    db_session,
) -> None:
    """A limiter keyed on the address, proved at the key rather than in prose."""
    limit = rate_limit.get_settings().booking_rate_limit_requests

    def request_from(host: str) -> Request:
        return Request({"type": "http", "client": (host, 1234), "headers": [], "path": "/api/events/x/book"})

    for _ in range(limit):
        rate_limit.booking_rate_limit(request_from("203.0.113.9"), db_session)
    with pytest.raises(Exception) as refused:
        rate_limit.booking_rate_limit(request_from("203.0.113.9"), db_session)
    assert getattr(refused.value, "status_code", None) == 429

    # The next address still has its own full budget.
    rate_limit.booking_rate_limit(request_from("203.0.113.10"), db_session)
