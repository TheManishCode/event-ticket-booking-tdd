"""Database access for bookings."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.booking import Booking


def create(session: Session, **fields) -> Booking:
    booking = Booking(**fields)
    session.add(booking)
    session.flush()
    return booking


def get(session: Session, booking_id: uuid.UUID) -> Booking | None:
    return session.get(Booking, booking_id)


def get_for_update(session: Session, booking_id: uuid.UUID) -> Booking | None:
    """Read the booking and hold its row lock until the transaction ends.

    The lock is what serialises two concurrent cancellations: the second one
    waits here, then sees the committed status and fails the guard.
    """
    statement = select(Booking).where(Booking.id == booking_id).with_for_update()
    return session.scalar(statement)


def find_by_idempotency_key(session: Session, user_id: uuid.UUID, key: str) -> Booking | None:
    statement = select(Booking).where(
        Booking.user_id == user_id, Booking.idempotency_key == key
    )
    return session.scalar(statement)


def list_for_user(session: Session, user_id: uuid.UUID) -> list[Booking]:
    statement = (
        select(Booking).where(Booking.user_id == user_id).order_by(Booking.booked_at.desc())
    )
    return list(session.scalars(statement))


def count_for_event(session: Session, event_id: uuid.UUID) -> int:
    statement = select(func.count()).select_from(Booking).where(Booking.event_id == event_id)
    return int(session.scalar(statement) or 0)
