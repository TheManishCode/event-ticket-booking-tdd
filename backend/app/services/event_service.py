"""Event rules: who may change what, and which failures are which."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.event import Event
from app.repositories import booking_repository, event_repository
from app.schemas.event import AddSeatsRequest, EventCreate, EventUpdate


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create(session: Session, payload: EventCreate, *, created_by: uuid.UUID) -> Event:
    event = event_repository.create(
        session,
        event_code=payload.event_code,
        name=payload.name.strip(),
        venue=payload.venue.strip(),
        category=payload.category,
        starts_at=payload.starts_at,
        ticket_price=payload.ticket_price,
        seats_total=payload.seats_total,
        created_by=created_by,
    )
    session.commit()
    return event


def get_or_404(session: Session, event_id: uuid.UUID) -> Event:
    event = event_repository.get(session, event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    return event


def update(session: Session, event_id: uuid.UUID, payload: EventUpdate) -> Event:
    event = get_or_404(session, event_id)
    changes = payload.model_dump(exclude_unset=True)
    if "event_code" in changes and changes["event_code"]:
        changes["event_code"] = event_repository.normalise_code(changes["event_code"])
    for field, value in changes.items():
        if field == "seats_total" and value is not None:
            # Growing the pool adds seats; shrinking below what is already sold is refused.
            delta = value - event.seats_total
            if event.seats_available + delta < 0:
                raise AppError(
                    "SEATS_BELOW_SOLD",
                    "The total cannot be lower than the seats already booked.",
                    422,
                )
            event.seats_available += delta
        setattr(event, field, value)
    event_repository.save(session, event)
    session.commit()
    return event


def delete(session: Session, event_id: uuid.UUID) -> None:
    event = get_or_404(session, event_id)
    if booking_repository.count_for_event(session, event_id) > 0:
        raise AppError(
            "HAS_BOOKINGS",
            "This event has bookings, so it cannot be deleted. Cancel the bookings first.",
            409,
        )
    event_repository.delete(session, event)
    session.commit()


def add_seats(session: Session, event_id: uuid.UUID, payload: AddSeatsRequest) -> Event:
    get_or_404(session, event_id)
    event = event_repository.increase_seats(session, event_id, payload.seats)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    session.commit()
    session.refresh(event)
    return event


def list_upcoming(session: Session) -> list[Event]:
    return event_repository.list_upcoming(session, _now())


def search(session: Session, **filters) -> list[Event]:
    return event_repository.search(session, now=_now(), **filters)


def price_of(event: Event) -> Decimal:
    return event.ticket_price
