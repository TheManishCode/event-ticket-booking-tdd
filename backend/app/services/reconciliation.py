"""Check that each event's seat count agrees with the rows that account for it.

Availability is stored on the event and derived from holds and bookings, and those
two can disagree if a row is deleted or edited outside the service layer: a
cleanup that deletes a booking by hand leaves its seats taken forever. Nothing in
the app can see that, because the number is only ever compared with itself.

This reads the relationship instead, logs every event that does not add up with
the numbers needed to understand it, and changes nothing. A wrong number that is
loud is a five-minute fix; one that is silent is a customer buying a seat that
does not exist.
"""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.booking import Booking
from app.models.event import Event
from app.models.hold import Hold

logger = logging.getLogger("app.reconcile")


def _counts(session: Session, event: Event) -> tuple[int, int]:
    held = session.scalar(
        select(func.coalesce(func.sum(Hold.tickets), 0)).where(
            Hold.event_id == event.id, Hold.status == "held"
        )
    )
    booked = session.scalar(
        select(func.coalesce(func.sum(Booking.tickets), 0)).where(
            Booking.event_id == event.id, Booking.status == "confirmed"
        )
    )
    return int(held or 0), int(booked or 0)


def check_availability(session: Session) -> list[dict[str, int | str]]:
    """Return one record per event whose stored availability does not add up."""
    mismatches: list[dict[str, int | str]] = []
    # populate_existing: the seat moves are Core UPDATEs, so the identity map can
    # still hold an older row. A check that reads a cached number checks nothing.
    for event in session.scalars(select(Event).execution_options(populate_existing=True)):
        held, booked = _counts(session, event)
        expected = event.seats_total - held - booked
        if expected == event.seats_available:
            continue
        mismatch = {
            "event_id": str(event.id),
            "event_code": event.event_code,
            "stored": event.seats_available,
            "expected": expected,
            "held": held,
            "booked": booked,
            "total": event.seats_total,
        }
        mismatches.append(mismatch)
        logger.warning(
            "seats_mismatch event_id=%s event_code=%s stored=%s expected=%s held=%s booked=%s total=%s",
            mismatch["event_id"],
            mismatch["event_code"],
            mismatch["stored"],
            mismatch["expected"],
            held,
            booked,
            event.seats_total,
        )
    return mismatches


def expected_available(session: Session, event_id: uuid.UUID) -> int | None:
    """What this event's availability should be, or None if the event is gone."""
    event = session.get(Event, event_id, populate_existing=True)
    if event is None:
        return None
    held, booked = _counts(session, event)
    return event.seats_total - held - booked
