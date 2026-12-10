"""Capacity that only ever grows on purpose, and limits on one account's appetite.

The bug these pin: returning a seat to availability also raised the event's
total, so every cancellation and every abandoned checkout permanently invented
capacity. The 240-seat seeded event read 247 after a few visits.
"""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.hold import Hold
from app.models.user import ROLE_ADMIN, User
from app.services import hold_service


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
