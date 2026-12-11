"""Booking, cancellation and the rules that protect the seat inventory."""

import logging
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.models.booking import Booking
from app.models.user import ROLE_ADMIN, User
from app.services import payments
from tests.second_factor import enrol as _second_factor


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    db_session.add(
        User(email="admin@example.com", password_hash=hash_password("admin password phrase"), role=ROLE_ADMIN)
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def user_headers(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def other_user_headers(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "ravi@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "ravi@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def event(client: TestClient, admin_headers: dict) -> dict:
    payload = {
        "event_code": "KATA-001",
        "name": "Kata Live",
        "venue": "Bengaluru",
        "category": "concert",
        "starts_at": "2030-01-01T18:30:00+00:00",
        "ticket_price": "499.00",
        "seats_total": 10,
    }
    return client.post("/api/events", json=payload, headers=admin_headers).json()


def test_booking_takes_seats_and_snapshots_the_price(
    client: TestClient, user_headers: dict, event: dict
) -> None:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": 3}, headers=user_headers)

    assert response.status_code == 201
    booking = response.json()
    assert booking["tickets"] == 3
    assert booking["status"] == "confirmed"
    assert booking["total_price"] in ("1497.00", "1497.0", 1497.0)
    remaining = client.get(f"/api/events/{event['id']}").json()["seats_available"]
    assert remaining == 7


def test_booking_more_tickets_than_available_is_refused_and_changes_nothing(
    client: TestClient, user_headers: dict, event: dict
) -> None:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": 11}, headers=user_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INSUFFICIENT_SEATS"
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == 10


def _age(db_session, event_id: str) -> None:
    """Move an event's start into the past, which is what time does."""
    from datetime import datetime, timedelta, timezone

    from app.models.event import Event

    row = db_session.get(Event, __import__("uuid").UUID(event_id))
    row.starts_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()
    db_session.expire_all()


def test_booking_a_past_event_is_refused(
    client: TestClient, admin_headers: dict, user_headers: dict, db_session
) -> None:
    # An event reaches the past by time passing, not by being created there, which
    # the API now refuses: age the row the way it really happens.
    past = client.post(
        "/api/events",
        json={
            "event_code": "PAST-1",
            "name": "Gone",
            "venue": "Mysuru",
            "category": "theatre",
            "starts_at": "2035-01-01T10:00:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 5,
        },
        headers=admin_headers,
    ).json()
    _age(db_session, past["id"])

    response = client.post(f"/api/events/{past['id']}/book", json={"tickets": 1}, headers=user_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVENT_PAST"


def test_booking_requires_authentication(client: TestClient, event: dict) -> None:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1})

    assert response.status_code == 401


def test_booking_a_missing_event_returns_404(client: TestClient, user_headers: dict) -> None:
    response = client.post(
        "/api/events/00000000-0000-0000-0000-000000000000/book",
        json={"tickets": 1},
        headers=user_headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "EVENT_NOT_FOUND"


def test_booking_zero_tickets_is_a_validation_error(
    client: TestClient, user_headers: dict, event: dict
) -> None:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": 0}, headers=user_headers)

    assert response.status_code == 422


def test_my_bookings_lists_only_the_callers_bookings(
    client: TestClient, user_headers: dict, other_user_headers: dict, event: dict
) -> None:
    client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=user_headers)
    client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=other_user_headers)

    response = client.get("/api/bookings/me", headers=user_headers)

    assert response.status_code == 200
    bookings = response.json()
    assert len(bookings) == 1
    assert bookings[0]["tickets"] == 1


def test_cancelling_returns_the_seats(client: TestClient, user_headers: dict, event: dict) -> None:
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 4}, headers=user_headers).json()

    response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == 10


def test_only_the_booker_can_cancel(
    client: TestClient, user_headers: dict, other_user_headers: dict, event: dict
) -> None:
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=user_headers).json()

    response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=other_user_headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_BOOKING_OWNER"


def test_a_booking_cannot_be_cancelled_twice(client: TestClient, user_headers: dict, event: dict) -> None:
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=user_headers).json()
    client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_CANCELLED"
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == 10


def test_a_booking_cannot_be_cancelled_after_the_event_starts(
    client: TestClient, admin_headers: dict, user_headers: dict, db_session
) -> None:
    soon = client.post(
        "/api/events",
        json={
            "event_code": "SOON-1",
            "name": "Starting",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2035-01-01T10:00:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 5,
        },
        headers=admin_headers,
    ).json()
    booking = client.post(f"/api/events/{soon['id']}/book", json={"tickets": 1}, headers=user_headers).json()
    _age(db_session, soon["id"])

    response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVENT_STARTED"


def test_an_event_with_bookings_cannot_be_deleted(
    client: TestClient, admin_headers: dict, user_headers: dict, event: dict
) -> None:
    client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=user_headers)

    response = client.delete(f"/api/events/{event['id']}", headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "HAS_BOOKINGS"


def test_the_booking_keeps_the_price_it_was_sold_at(
    client: TestClient, admin_headers: dict, user_headers: dict, event: dict
) -> None:
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=user_headers).json()
    client.put(f"/api/events/{event['id']}", json={"ticket_price": "999.00"}, headers=admin_headers)

    response = client.get("/api/bookings/me", headers=user_headers)

    assert response.json()[0]["total_price"] in ("998.00", "998.0", 998.0)
    assert booking["total_price"] in ("998.00", "998.0", 998.0)


def test_the_same_idempotency_key_does_not_book_twice(
    client: TestClient, user_headers: dict, event: dict
) -> None:
    headers = {**user_headers, "Idempotency-Key": "9f0c1c1e-0000-4000-8000-000000000001"}
    first = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers)
    second = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=headers)

    assert first.status_code == 201
    assert second.status_code in (200, 201)
    assert second.json()["id"] == first.json()["id"]
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == 8


def test_the_event_list_shows_the_seats_a_booking_took(
    client: TestClient, user_headers: dict, event: dict
) -> None:
    client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=user_headers)

    listed = next(e for e in client.get("/api/events").json() if e["id"] == event["id"])
    detail = client.get(f"/api/events/{event['id']}").json()

    # A list that still says 10 after a booking of 2 is the defect this pins.
    assert listed["seats_available"] == 8
    assert detail["seats_available"] == 8


def test_more_than_twenty_tickets_in_one_booking_is_refused(
    client: TestClient, user_headers: dict, admin_headers: dict
) -> None:
    big = client.post(
        "/api/events",
        json={
            "event_code": "BIG-1",
            "name": "Big Room",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2030-06-01T18:30:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 500,
        },
        headers=admin_headers,
    ).json()

    response = client.post(f"/api/events/{big['id']}/book", json={"tickets": 21}, headers=user_headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "TOO_MANY_TICKETS"
    assert client.get(f"/api/events/{big['id']}").json()["seats_available"] == 500


def test_twenty_tickets_is_allowed(client: TestClient, user_headers: dict, admin_headers: dict) -> None:
    big = client.post(
        "/api/events",
        json={
            "event_code": "BIG-2",
            "name": "Big Room Two",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2030-06-02T18:30:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 500,
        },
        headers=admin_headers,
    ).json()

    response = client.post(f"/api/events/{big['id']}/book", json={"tickets": 20}, headers=user_headers)

    assert response.status_code == 201
    assert response.json()["tickets"] == 20


@pytest.mark.parametrize("tickets", [0, -1, -20])
def test_zero_and_negative_tickets_are_refused_not_treated_as_one(
    client: TestClient, user_headers: dict, event: dict, tickets: int
) -> None:
    response = client.post(f"/api/events/{event['id']}/book", json={"tickets": tickets}, headers=user_headers)

    assert response.status_code == 422
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == 10


# --- a cancelled paid booking gets its money back through the seam ------------
#
# The gateway is a recording stub, never a live one: these tests prove the call
# path and what happens when it fails, which is all that can be proved before a
# provider is chosen. What they cannot prove is that a real provider pays out.


class _RefundRaises:
    """A gateway whose refund blows up, the way a network failure would."""

    def charge(self, intent):  # pragma: no cover - not used on this path
        raise AssertionError("this test never charges")

    def refund(self, reference, amount):
        raise TimeoutError("the gateway did not answer")


class _RefundRefused:
    """A gateway that answers, and says the refund did not go through."""

    def charge(self, intent):  # pragma: no cover - not used on this path
        raise AssertionError("this test never charges")

    def refund(self, reference, amount):
        return payments.RefundResult(reference=None, amount=amount, reason="card expired")


@pytest.fixture
def paid_booking(client: TestClient, user_headers: dict, event: dict, db_session) -> dict:
    """A booking that carries a payment reference, as a paid one does."""
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 2}, headers=user_headers).json()
    row = db_session.get(Booking, uuid.UUID(booking["id"]))
    row.payment_reference = "ch_paid_123"
    db_session.commit()
    return booking


@pytest.fixture
def gateway():
    def install(gateway):
        payments.set_gateway(gateway)
        return gateway

    yield install
    payments.set_gateway(None)


def test_cancelling_a_paid_booking_refunds_the_whole_charge(
    client: TestClient, user_headers: dict, paid_booking: dict, gateway
) -> None:
    recorder = gateway(payments.RecordingGateway())

    response = client.post(f"/api/bookings/{paid_booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert recorder.refunds == [("ch_paid_123", Decimal(paid_booking["total_price"]))]


def test_a_refund_that_raises_still_cancels_and_is_logged_as_unpaid(
    client: TestClient, user_headers: dict, paid_booking: dict, gateway, caplog
) -> None:
    gateway(_RefundRaises())

    with caplog.at_level(logging.ERROR, logger="app.services.booking_service"):
        response = client.post(f"/api/bookings/{paid_booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert "refund_failed" in caplog.text
    assert "ch_paid_123" in caplog.text


def test_a_refund_the_gateway_refuses_is_logged_not_swallowed(
    client: TestClient, user_headers: dict, paid_booking: dict, gateway, caplog
) -> None:
    gateway(_RefundRefused())

    with caplog.at_level(logging.ERROR, logger="app.services.booking_service"):
        response = client.post(f"/api/bookings/{paid_booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 200
    assert "refund_failed" in caplog.text
    assert "card expired" in caplog.text


def test_a_booking_that_was_never_paid_asks_no_one_for_a_refund(
    client: TestClient, user_headers: dict, event: dict, gateway, caplog
) -> None:
    recorder = gateway(payments.RecordingGateway())
    booking = client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=user_headers).json()

    with caplog.at_level(logging.INFO, logger="app.services.booking_service"):
        response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    assert response.status_code == 200
    assert recorder.refunds == []
    assert "refund_not_needed" in caplog.text
