"""Every path that moves seat availability, checked against one invariant.

The three availability bugs so far were each found by a test asserting its own
expected number, which is why a fourth could hide in a path nobody wrote a test
for. These tests assert `available + held + booked == total` after every state
change instead, so a path that takes a seat without ever giving it back fails
here even if nobody thought to check that path's numbers.
"""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.booking import Booking
from app.models.event import Event
from app.models.user import ROLE_ADMIN, User
from app.services import hold_service
from tests.invariants import assert_seats_add_up
from tests.second_factor import enrol as _second_factor

PASSWORD = "correct horse battery"


def admin_headers(client: TestClient, db_session: Session) -> dict:
    user = User(
        email="invariant-admin@example.com",
        password_hash=hash_password("admin password phrase"),
        role=ROLE_ADMIN,
    )
    db_session.add(user)
    db_session.commit()
    token = client.post(
        "/api/auth/login",
        json={"email": "invariant-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


def buyer(client: TestClient, email: str = "invariant-buyer@example.com") -> dict:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    token = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_event(client: TestClient, headers: dict, seats: int = 10, days: int = 3) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"INV-{uuid.uuid4().hex[:8].upper()}",
            "name": "Invariant Kata",
            "venue": "Mysuru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(),
            "ticket_price": "500.00",
            "seats_total": seats,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def event_id_of(payload: dict) -> uuid.UUID:
    return uuid.UUID(payload["id"])


def test_a_direct_booking_and_its_cancel_keep_the_seats_adding_up(
    client: TestClient, db_session: Session
) -> None:
    """The path the auditor exercised: book, then cancel, no hold involved."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)

    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 3}, headers=headers)
    assert booking.status_code == 201, booking.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a direct booking")
    assert (counts["available"], counts["booked"], counts["held"]) == (7, 3, 0)

    cancel = client.post(f"/api/bookings/{booking.json()['id']}/cancel", headers=headers)
    assert cancel.status_code == 200, cancel.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="cancelling it")
    assert (counts["available"], counts["booked"]) == (10, 0)


def test_a_booking_made_from_a_hold_and_its_cancel_keep_the_seats_adding_up(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)

    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 4}, headers=headers)
    assert hold.status_code == 201, hold.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a hold")
    assert (counts["available"], counts["held"]) == (6, 4)

    booking = client.post(f"/api/holds/{hold.json()['id']}/confirm", headers=headers)
    assert booking.status_code == 201, booking.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="confirming the hold")
    assert (counts["available"], counts["held"], counts["booked"]) == (6, 0, 4)

    cancel = client.post(f"/api/bookings/{booking.json()['id']}/cancel", headers=headers)
    assert cancel.status_code == 200, cancel.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="cancelling that booking")
    assert (counts["available"], counts["booked"]) == (10, 0)


def test_releasing_a_hold_returns_its_seats_once(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 2}, headers=headers).json()

    assert client.post(f"/api/holds/{hold['id']}/release", headers=headers).status_code == 200
    counts = assert_seats_add_up(db_session, event_id_of(event), context="releasing a hold")
    assert (counts["available"], counts["held"]) == (10, 0)

    # Releasing twice is allowed and must not return the seats a second time.
    assert client.post(f"/api/holds/{hold['id']}/release", headers=headers).status_code == 200
    counts = assert_seats_add_up(db_session, event_id_of(event), context="releasing it twice")
    assert counts["available"] == 10


def test_an_expired_hold_returns_its_seats_and_cannot_then_be_confirmed(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    hold = client.post(f"/api/events/{event['id']}/hold", json={"tickets": 3}, headers=headers).json()

    hold_service.reap_expired(db_session, now=datetime.now(timezone.utc) + timedelta(minutes=30))
    counts = assert_seats_add_up(db_session, event_id_of(event), context="the reaper")
    assert (counts["available"], counts["held"]) == (10, 0)

    refused = client.post(f"/api/holds/{hold['id']}/confirm", headers=headers)
    assert refused.status_code == 409
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a refused confirm")
    assert counts["available"] == 10

    # Reaping again finds nothing to do, so the seats cannot come back twice.
    hold_service.reap_expired(db_session, now=datetime.now(timezone.utc) + timedelta(minutes=30))
    assert assert_seats_add_up(db_session, event_id_of(event), context="reaping twice")["available"] == 10


def test_cancelling_twice_returns_the_seats_once(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers).json()

    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=headers).status_code == 200
    second = client.post(f"/api/bookings/{booking['id']}/cancel", headers=headers)

    assert second.status_code == 409
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a second cancel")
    assert counts["available"] == 10


def test_a_cancel_after_the_event_started_is_refused_and_keeps_the_seat_sold(
    client: TestClient, db_session: Session
) -> None:
    """Refusing the cancel must not return the seat, or the event would oversell."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers).json()

    row = db_session.get(Event, event_id_of(event))
    row.starts_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    refused = client.post(f"/api/bookings/{booking['id']}/cancel", headers=headers)

    assert refused.status_code == 409
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a refused late cancel")
    assert (counts["available"], counts["booked"]) == (8, 2)


def test_an_admin_adding_seats_moves_both_counters(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)

    added = client.post(f"/api/events/{event['id']}/add-seats", json={"seats": 5}, headers=admin)

    assert added.status_code == 200, added.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="an admin adding seats")
    assert (counts["available"], counts["total"]) == (15, 15)


def test_shrinking_and_restoring_the_total_keeps_the_seats_adding_up(
    client: TestClient, db_session: Session
) -> None:
    """The one path that moves availability outside the named operations."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers)

    payload = {
        "event_code": event["event_code"],
        "name": event["name"],
        "venue": event["venue"],
        "category": event["category"],
        "starts_at": event["starts_at"],
        "ticket_price": event["ticket_price"],
        "seats_total": 8,
    }
    shrunk = client.put(f"/api/events/{event['id']}", json=payload, headers=admin)
    assert shrunk.status_code == 200, shrunk.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="shrinking the total")
    assert (counts["available"], counts["booked"], counts["total"]) == (6, 2, 8)

    restored = client.put(f"/api/events/{event['id']}", json={**payload, "seats_total": 10}, headers=admin)
    assert restored.status_code == 200, restored.text
    counts = assert_seats_add_up(db_session, event_id_of(event), context="restoring the total")
    assert (counts["available"], counts["booked"], counts["total"]) == (8, 2, 10)


def test_a_read_that_reaps_expired_holds_keeps_the_seats_adding_up(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=10)
    headers = buyer(client)
    client.post(f"/api/events/{event['id']}/hold", json={"tickets": 3}, headers=headers)

    # Make the hold look abandoned without waiting ten minutes for it.
    from app.models.hold import Hold

    for hold in db_session.query(Hold).all():
        hold.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    listing = client.get("/api/events")
    assert listing.status_code == 200
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a read that reaps")
    assert (counts["available"], counts["held"]) == (10, 0)


def test_a_booking_on_a_started_event_that_is_refused_keeps_the_seats_adding_up(
    client: TestClient, db_session: Session
) -> None:
    """A refused booking must leave the count alone, whichever way it was refused."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=4)
    headers = buyer(client)
    row = db_session.get(Event, event_id_of(event))
    row.starts_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    refused = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers)

    assert refused.status_code in (409, 422)
    counts = assert_seats_add_up(db_session, event_id_of(event), context="a refused booking")
    assert counts["available"] == 4


def test_a_cancelled_booking_is_never_counted_as_sold(client: TestClient, db_session: Session) -> None:
    """Fifteen cancels and nothing sold must read as a full event, not a leaky one."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin, seats=20)
    headers = buyer(client)

    for _ in range(15):
        booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=headers)
        assert booking.status_code == 201, booking.text
        assert client.post(f"/api/bookings/{booking.json()['id']}/cancel", headers=headers).status_code == 200

    counts = assert_seats_add_up(db_session, event_id_of(event), context="fifteen cancels")
    assert counts["available"] == 20
    assert db_session.query(Booking).filter(Booking.status == "cancelled").count() == 15
