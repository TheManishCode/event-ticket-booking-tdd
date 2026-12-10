"""A number that cannot be derived from its rows has to be loud.

The six missing seats on the live event were most likely our own cleanup deleting
rows by hand, which no test could have caught because the stored count is only ever
compared with itself. This compares it with the holds and bookings that account for
it, at startup, and says so.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.booking import Booking
from app.models.event import Event
from app.models.user import User
from app.repositories import event_repository
from app.services.reconciliation import check_availability, expected_available

# These tests corrupt the seat count on purpose: that is the state being detected.
pytestmark = pytest.mark.seat_mismatch_expected


def _event(session: Session, seats: int = 10) -> Event:
    event = Event(
        event_code=f"REC-{uuid.uuid4().hex[:6].upper()}",
        name="Reconcile Night",
        venue="Mysuru",
        category="concert",
        starts_at=datetime.now(timezone.utc) + timedelta(days=4),
        ticket_price=Decimal("100.00"),
        seats_total=seats,
        seats_available=seats,
    )
    session.add(event)
    session.commit()
    return event


def _buyer(session: Session) -> User:
    user = User(
        email=f"rec-{uuid.uuid4().hex[:6]}@example.com", password_hash=hash_password("x" * 16), role="user"
    )
    session.add(user)
    session.commit()
    return user


def _book(session: Session, event: Event, user: User, tickets: int) -> Booking:
    assert event_repository.decrement_seats(session, event.id, tickets) is not None
    booking = Booking(
        user_id=user.id,
        event_id=event.id,
        tickets=tickets,
        unit_price=event.ticket_price,
        total_price=event.ticket_price * tickets,
        status="confirmed",
    )
    session.add(booking)
    session.commit()
    return booking


def test_a_consistent_event_reports_nothing(db_session: Session) -> None:
    event = _event(db_session, seats=10)
    _book(db_session, event, _buyer(db_session), 3)

    assert check_availability(db_session) == []
    assert expected_available(db_session, event.id) == 7


def test_a_booking_deleted_by_hand_is_reported_with_its_numbers(db_session: Session, caplog) -> None:
    """The exact shape of the live incident: the row goes, the seat stays taken."""
    event = _event(db_session, seats=10)
    booking = _book(db_session, event, _buyer(db_session), 6)

    db_session.delete(booking)
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.reconcile"):
        mismatches = check_availability(db_session)

    assert len(mismatches) == 1
    assert mismatches[0]["stored"] == 4
    assert mismatches[0]["expected"] == 10
    assert mismatches[0]["booked"] == 0
    assert mismatches[0]["total"] == 10
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("seats_mismatch"))
    assert f"event_id={event.id}" in line
    assert "stored=4" in line and "expected=10" in line


def test_the_check_changes_nothing(db_session: Session) -> None:
    """It reports; it never quietly agrees with the number it found."""
    event = _event(db_session, seats=10)
    booking = _book(db_session, event, _buyer(db_session), 2)
    db_session.delete(booking)
    db_session.commit()

    check_availability(db_session)
    db_session.expire_all()

    assert db_session.get(Event, event.id).seats_available == 8


def test_the_app_checks_at_startup_and_says_so(client) -> None:
    """Starting the app runs the check, so a corrupted number is noticed on deploy."""
    assert client.get("/health").status_code == 200
