"""Database access for events, including the seat inventory operations."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.event import Event


def normalise_code(event_code: str) -> str:
    return event_code.strip().upper()


def get(session: Session, event_id: uuid.UUID) -> Event | None:
    return session.get(Event, event_id)


def create(session: Session, **fields) -> Event:
    fields["event_code"] = normalise_code(fields["event_code"])
    event = Event(seats_available=fields["seats_total"], **fields)
    session.add(event)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise AppError("EVENT_CODE_TAKEN", "Another event already uses that event code.", 409) from exc
    return event


def save(session: Session, event: Event) -> Event:
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise AppError("EVENT_CODE_TAKEN", "Another event already uses that event code.", 409) from exc
    return event


def delete(session: Session, event: Event) -> None:
    session.delete(event)
    session.flush()


def list_upcoming(session: Session, now: datetime) -> list[Event]:
    statement = select(Event).where(Event.starts_at > now).order_by(Event.starts_at)
    return list(session.scalars(statement))


def search(
    session: Session,
    *,
    now: datetime,
    name: str | None = None,
    venue: str | None = None,
    category: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    only_upcoming: bool = True,
) -> list[Event]:
    statement = select(Event)
    if only_upcoming:
        statement = statement.where(Event.starts_at > now)
    if name:
        statement = statement.where(Event.name.ilike(f"%{name.strip()}%"))
    if venue:
        statement = statement.where(Event.venue.ilike(f"%{venue.strip()}%"))
    if category:
        statement = statement.where(Event.category == category)
    if date_from:
        statement = statement.where(Event.starts_at >= date_from)
    if date_to:
        statement = statement.where(Event.starts_at <= date_to)
    if min_price is not None:
        statement = statement.where(Event.ticket_price >= min_price)
    if max_price is not None:
        statement = statement.where(Event.ticket_price <= max_price)
    return list(session.scalars(statement.order_by(Event.starts_at)))


def decrement_seats(session: Session, event_id: uuid.UUID, tickets: int) -> int | None:
    """Atomically take `tickets` seats off an event that has not started.

    Returns the remaining seat count, or None when the guard failed (missing event,
    past event, or not enough seats). The predicate is evaluated under the row lock
    the UPDATE takes, so two concurrent callers cannot both pass it.
    """
    statement = (
        Event.__table__.update()
        .where(
            Event.__table__.c.id == event_id,
            Event.__table__.c.seats_available >= tickets,
            Event.__table__.c.starts_at > func.now(),
        )
        .values(seats_available=Event.__table__.c.seats_available - tickets)
        .returning(Event.__table__.c.seats_available)
    )
    result = session.execute(statement).scalar_one_or_none()
    return result


def return_seats(session: Session, event_id: uuid.UUID, seats: int) -> Event | None:
    """Put seats back into availability without touching the event's capacity.

    A cancellation or an abandoned hold releases seats that were always part of
    the event, so the total must not move: growing it would quietly sell the same
    event twice, and the mistake is invisible until the venue is over capacity.
    """
    statement = (
        Event.__table__.update()
        .where(Event.__table__.c.id == event_id)
        .values(seats_available=Event.__table__.c.seats_available + seats)
        .returning(Event.__table__.c.id)
    )
    updated = session.execute(statement).scalar_one_or_none()
    if updated is None:
        return None
    return session.get(Event, event_id)


def add_capacity(session: Session, event_id: uuid.UUID, seats: int) -> Event | None:
    """The only operation that may raise a total: an administrator adding seats.

    Both counters move together, because the seats are new inventory.
    """
    statement = (
        Event.__table__.update()
        .where(Event.__table__.c.id == event_id)
        .values(
            seats_available=Event.__table__.c.seats_available + seats,
            seats_total=Event.__table__.c.seats_total + seats,
        )
        .returning(Event.__table__.c.id)
    )
    updated = session.execute(statement).scalar_one_or_none()
    if updated is None:
        return None
    return session.get(Event, event_id)
