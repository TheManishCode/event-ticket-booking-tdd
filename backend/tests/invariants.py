"""One statement about seat arithmetic that every test can assert.

Availability is the number a customer and an organiser both trust, and it is the
number three separate bugs have now broken. Each of those was caught by a test
checking its own expected number, which means a path nobody thought to write a
test for could move the count and stay invisible. This asserts the relationship
instead: the seats an event has are the seats it still has, plus the seats held
for a checkout, plus the seats sold. Whatever a path does, that has to stay true.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.booking import Booking
from app.models.event import Event
from app.models.hold import Hold


def seat_counts(session: Session, event_id: uuid.UUID) -> dict[str, int]:
    """Available, held, booked and total, read fresh from the database."""
    session.expire_all()
    event = session.get(Event, event_id)
    assert event is not None, "the event is gone"
    # A hold counts as holding its seats until its status changes, because that
    # status change is what returns them. An expired hold that nobody has reaped
    # yet is still holding its seats, and pretending otherwise would hide a
    # reaper that never runs.
    held = session.scalar(
        select(func.coalesce(func.sum(Hold.tickets), 0)).where(
            Hold.event_id == event_id, Hold.status == "held"
        )
    )
    booked = session.scalar(
        select(func.coalesce(func.sum(Booking.tickets), 0)).where(
            Booking.event_id == event_id, Booking.status == "confirmed"
        )
    )
    return {
        "available": event.seats_available,
        "held": int(held or 0),
        "booked": int(booked or 0),
        "total": event.seats_total,
    }


def assert_seats_add_up(session: Session, event_id: uuid.UUID, *, context: str = "") -> dict[str, int]:
    """available + held + booked == total, or the test fails with the numbers."""
    counts = seat_counts(session, event_id)
    where = f" after {context}" if context else ""
    assert counts["available"] >= 0, f"available went negative{where}: {counts}"
    assert counts["held"] >= 0 and counts["booked"] >= 0, f"a negative count{where}: {counts}"
    assert counts["available"] + counts["held"] + counts["booked"] == counts["total"], (
        f"seats do not add up{where}: {counts}"
    )
    return counts
