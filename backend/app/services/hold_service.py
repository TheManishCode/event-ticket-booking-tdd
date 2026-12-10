"""Hold-then-confirm reservations.

The seat is taken out of inventory the moment a hold is created, using the same
conditional update a booking uses, so a hold is as safe against overselling as a
booking. What a hold adds is a deadline: if the holder does not confirm in time,
the seats go back without anyone doing anything.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.booking import STATUS_CONFIRMED, Booking
from app.models.event import Event
from app.models.hold import STATUS_CONFIRMED as HOLD_CONFIRMED
from app.models.hold import (
    STATUS_EXPIRED,
    STATUS_HELD,
    STATUS_RELEASED,
    Hold,
)
from app.repositories import event_repository
from app.services import ticket_limits


def _ttl() -> timedelta:
    return timedelta(minutes=get_settings().hold_ttl_minutes)


def _seats_left_message(seats: int) -> str:
    """Say how many are left in words a person would use."""
    if seats == 0:
        return "This event is sold out."
    if seats == 1:
        return "Only 1 seat is left for this event."
    return f"Only {seats} seats are left for this event."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """PostgreSQL returns aware datetimes; be explicit so comparisons cannot lie."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def expire_due(session: Session, *, event_id: uuid.UUID | None = None, now: datetime | None = None) -> int:
    """Return the seats of every hold that has run out. Idempotent."""
    moment = now or _now()
    statement = select(Hold).where(Hold.status == STATUS_HELD, Hold.expires_at <= moment)
    if event_id is not None:
        statement = statement.where(Hold.event_id == event_id)
    expired = list(session.scalars(statement))
    for hold in expired:
        hold.status = STATUS_EXPIRED
        event_repository.return_seats(session, hold.event_id, hold.tickets)
    if expired:
        session.flush()
    return len(expired)


def reap_expired(session: Session, *, now: datetime | None = None) -> int:
    """The reaper's entry point: expire stale holds and commit the seat returns."""
    count = expire_due(session, now=now)
    session.commit()
    return count


def create(session: Session, *, user_id: uuid.UUID, event_id: uuid.UUID, tickets: int) -> Hold:
    ceiling = get_settings().max_tickets_per_booking
    if tickets > ceiling:
        raise AppError(
            "TOO_MANY_TICKETS",
            f"You can book up to {ceiling} seats at a time.",
            400,
            {"requested": tickets, "max": ceiling},
        )
    expire_due(session, event_id=event_id)
    event = event_repository.get(session, event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    if _as_utc(event.starts_at) <= _now():
        raise AppError("EVENT_PAST", "That event has already started.", 409)

    ticket_limits.refuse_over_account_cap(
        session, user_id=user_id, event_id=event_id, tickets=tickets
    )

    remaining = event_repository.decrement_seats(session, event_id, tickets)
    if remaining is None:
        session.rollback()
        raise AppError(
            "INSUFFICIENT_SEATS",
            _seats_left_message(event.seats_available),
            409,
        )

    hold = Hold(
        user_id=user_id,
        event_id=event_id,
        tickets=tickets,
        unit_price=event.ticket_price,
        status=STATUS_HELD,
        expires_at=_now() + _ttl(),
    )
    session.add(hold)
    session.commit()
    session.refresh(hold)
    return hold


def _owned_hold(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> Hold:
    hold = session.get(Hold, hold_id)
    if hold is None or hold.user_id != user_id:
        raise AppError("HOLD_NOT_FOUND", "That hold does not exist.", 404)
    return hold


def confirm(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> tuple[Hold, Booking]:
    hold = _owned_hold(session, user_id=user_id, hold_id=hold_id)
    expire_due(session, event_id=hold.event_id)
    session.refresh(hold)
    if hold.status == STATUS_EXPIRED:
        raise AppError("HOLD_EXPIRED", "That hold expired. Start again to reserve seats.", 409)
    if hold.status != STATUS_HELD:
        raise AppError("HOLD_NOT_PENDING", "That hold was already used.", 409)

    event = session.get(Event, hold.event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    if _as_utc(event.starts_at) <= _now():
        raise AppError("EVENT_PAST", "That event has already started.", 409)

    booking = Booking(
        user_id=user_id,
        event_id=hold.event_id,
        tickets=hold.tickets,
        unit_price=hold.unit_price,
        total_price=hold.unit_price * hold.tickets,
        status=STATUS_CONFIRMED,
    )
    session.add(booking)
    session.flush()
    hold.status = HOLD_CONFIRMED
    hold.booking_id = booking.id
    session.commit()
    session.refresh(booking)
    session.refresh(hold)
    return hold, booking


def release(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> Hold:
    hold = _owned_hold(session, user_id=user_id, hold_id=hold_id)
    if hold.status == STATUS_HELD:
        hold.status = STATUS_RELEASED
        event_repository.return_seats(session, hold.event_id, hold.tickets)
        session.commit()
        session.refresh(hold)
    return hold


def get(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> Hold:
    hold = _owned_hold(session, user_id=user_id, hold_id=hold_id)
    expire_due(session, event_id=hold.event_id)
    session.commit()
    session.refresh(hold)
    return hold
