"""Administrator actions: a no-show's seat, and a number that needs repairing.

A customer cannot cancel after the doors open, because that would erase the record
that they did not turn up. An administrator can, and the action is attributable:
the change log says who returned the seat, for which booking, and whether the
event had already started.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.booking import Booking
from app.models.change_log import ChangeLog
from app.models.event import Event
from app.models.user import ROLE_ADMIN, User
from tests.invariants import assert_seats_add_up

PASSWORD = "correct horse battery"


def admin_user(db_session: Session) -> User:
    user = User(
        email="actions-admin@example.com",
        password_hash=hash_password("admin password phrase"),
        role=ROLE_ADMIN,
    )
    db_session.add(user)
    db_session.commit()
    return user


def admin_headers(client: TestClient, db_session: Session) -> dict:
    admin_user(db_session)
    token = client.post(
        "/api/auth/login",
        json={"email": "actions-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def buyer_headers(client: TestClient, email: str = "actions-buyer@example.com") -> dict:
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    token = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_event(client: TestClient, headers: dict, seats: int = 10, days: int = 3) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"ADM-{uuid.uuid4().hex[:8].upper()}",
            "name": "Admin Actions Night",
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


def book(client: TestClient, headers: dict, event: dict, tickets: int = 2) -> dict:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": tickets}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def start_the_event(db_session: Session, event: dict) -> None:
    row = db_session.get(Event, uuid.UUID(event["id"]))
    row.starts_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()


def test_a_customer_cannot_cancel_after_the_event_started(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event)
    start_the_event(db_session, event)

    refused = client.post(f"/api/bookings/{booking['id']}/cancel", headers=buyer)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "EVENT_STARTED"
    counts = assert_seats_add_up(db_session, uuid.UUID(event["id"]), context="a refused customer cancel")
    assert (counts["available"], counts["booked"]) == (8, 2)


def test_an_administrator_can_return_a_no_shows_seat_after_the_start(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event)
    start_the_event(db_session, event)

    cancelled = client.post(
        f"/api/admin/bookings/{booking['id']}/cancel",
        json={"reason": "no-show, seat released to the organiser"},
        headers=admin,
    )

    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    counts = assert_seats_add_up(db_session, uuid.UUID(event["id"]), context="an admin cancel")
    assert (counts["available"], counts["booked"]) == (10, 0)


def test_the_administrator_action_is_attributable(client: TestClient, db_session: Session) -> None:
    """A seat returned after the start has to name the person who returned it."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event)
    start_the_event(db_session, event)

    client.post(
        f"/api/admin/bookings/{booking['id']}/cancel",
        json={"reason": "no-show, seat released to the organiser"},
        headers=admin,
    )

    entries = db_session.query(ChangeLog).all()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.action == "booking_cancelled_by_admin"
    assert entry.actor_email == "actions-admin@example.com"
    assert str(entry.target_id) == booking["id"]
    assert '"event_had_started": true' in entry.details
    assert '"tickets": 2' in entry.details
    assert "no-show" in entry.details


def test_a_customer_cannot_use_the_administrator_endpoint(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event)
    start_the_event(db_session, event)

    refused = client.post(
        f"/api/admin/bookings/{booking['id']}/cancel", json={"reason": "please"}, headers=buyer
    )

    assert refused.status_code == 403
    counts = assert_seats_add_up(db_session, uuid.UUID(event["id"]), context="a refused admin call")
    assert counts["booked"] == 2


def test_cancelling_the_same_booking_twice_returns_the_seats_once(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event)

    first = client.post(
        f"/api/admin/bookings/{booking['id']}/cancel", json={"reason": "duplicate request"}, headers=admin
    )
    second = client.post(
        f"/api/admin/bookings/{booking['id']}/cancel", json={"reason": "duplicate request"}, headers=admin
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "ALREADY_CANCELLED"
    counts = assert_seats_add_up(db_session, uuid.UUID(event["id"]), context="a second admin cancel")
    assert counts["available"] == 10
    assert db_session.query(ChangeLog).count() == 1


def test_an_administrator_repairs_a_count_that_a_cleanup_broke(
    client: TestClient, db_session: Session
) -> None:
    """The live incident: a booking deleted by hand left its seats taken."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    booking = book(client, buyer, event, tickets=6)

    # A cleanup deletes the row directly, the way the sweep round did.
    db_session.delete(db_session.get(Booking, uuid.UUID(booking["id"])))
    db_session.commit()

    repaired = client.post(f"/api/admin/events/{event['id']}/reconcile", headers=admin)

    assert repaired.status_code == 200, repaired.text
    assert repaired.json() == {"changed": True, "available": 10, "before": 4}
    assert_seats_add_up(db_session, uuid.UUID(event["id"]), context="a repaired count")
    entry = db_session.query(ChangeLog).filter(ChangeLog.action == "seats_reconciled").one()
    assert '"seats_before": 4' in entry.details and '"seats_after": 10' in entry.details


def test_a_consistent_event_needs_no_repair(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    book(client, buyer, event, tickets=3)

    repaired = client.post(f"/api/admin/events/{event['id']}/reconcile", headers=admin)

    assert repaired.status_code == 200
    assert repaired.json() == {"changed": False, "available": 7, "before": 7}


@pytest.mark.seat_mismatch_expected
def test_a_repair_refuses_when_the_rows_themselves_disagree(
    client: TestClient, db_session: Session, caplog
) -> None:
    """Two answers are different things: "I fixed it" and "the data contradicts itself"."""
    admin = admin_headers(client, db_session)
    event = make_event(client, admin)
    buyer = buyer_headers(client)
    book(client, buyer, event, tickets=8)

    # Corrupt the capacity underneath the bookings: 8 sold, total now says 5.
    row = db_session.get(Event, uuid.UUID(event["id"]))
    row.seats_total = 5
    db_session.commit()

    import logging

    with caplog.at_level(logging.ERROR, logger="app.reconcile"):
        refused = client.post(f"/api/admin/events/{event['id']}/reconcile", headers=admin)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "SEATS_DISAGREE"
    message = refused.json()["error"]["message"]
    assert "nothing was changed" in message
    assert "administrator needs to look" in message
    assert refused.json()["error"]["details"]["expected"] == -3
    assert any(r.getMessage().startswith("seats_repair_refused") for r in caplog.records)
    db_session.expire_all()
    assert db_session.get(Event, uuid.UUID(event["id"])).seats_available == 2
