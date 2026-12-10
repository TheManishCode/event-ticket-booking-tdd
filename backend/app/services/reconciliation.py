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

from app.core.errors import AppError
from app.models.booking import Booking
from app.models.event import Event
from app.models.hold import Hold
from app.models.user import User
from app.services import change_log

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


def repair_availability(session: Session, *, event_id: uuid.UUID, actor: User) -> dict[str, object]:
    """Recompute an event's availability from its rows, or refuse and say why.

    Applying a repair is safe only when the rows themselves agree: total minus held
    minus booked has to land between zero and the total. When it does not, the data
    contradicts itself, and guessing would hide the contradiction instead of
    surfacing it, so this refuses, logs at error with the numbers, and says in plain
    words that an administrator has to look at the bookings.
    """
    event = session.get(Event, event_id, populate_existing=True)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)

    held, booked = _counts(session, event)
    expected = event.seats_total - held - booked
    if expected < 0 or expected > event.seats_total:
        logger.error(
            "seats_repair_refused event_id=%s event_code=%s stored=%s expected=%s held=%s booked=%s total=%s",
            event.id,
            event.event_code,
            event.seats_available,
            expected,
            held,
            booked,
            event.seats_total,
        )
        # Say which direction and by how much, in words someone can investigate:
        # the structured numbers are for machines, the sentence is for the admin.
        over = held + booked - event.seats_total
        raise AppError(
            "SEATS_DISAGREE",
            f"The bookings and holds for this event account for {over} more "
            f"{'seat' if over == 1 else 'seats'} than the event says it has "
            f"({event.seats_total}). Nothing was changed. An administrator needs to look at "
            "the bookings for this event before it can be repaired.",
            409,
            {"stored": event.seats_available, "expected": expected, "held": held, "booked": booked},
        )

    before = event.seats_available
    changed = before != expected
    if changed:
        event.seats_available = expected
    change_log.record(
        session,
        actor=actor,
        action="seats_reconciled",
        target_type="event",
        target_id=event.id,
        seats_before=before,
        seats_after=expected,
        held=held,
        booked=booked,
        total=event.seats_total,
    )
    session.commit()
    logger.info(
        "seats_repaired event_id=%s changed=%s before=%s after=%s", event.id, changed, before, expected
    )
    return {"changed": changed, "available": expected, "before": before}
