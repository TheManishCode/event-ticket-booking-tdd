"""How many seats one account may hold for one event.

Two rules protect an event from a single buyer: a per-order ceiling (in the
booking and hold services) and a per-account ceiling across orders and live
holds. The second is the one that matters for abuse: twenty seats an order is
generous, twenty seats a hundred times is a scalper.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.booking import STATUS_CONFIRMED, Booking
from app.models.hold import STATUS_HELD, Hold


def claimed_by_account(session: Session, *, user_id: uuid.UUID, event_id: uuid.UUID) -> int:
    """Tickets this account already holds for this event, bookings and holds alike."""
    booked = session.scalar(
        select(func.coalesce(func.sum(Booking.tickets), 0)).where(
            Booking.user_id == user_id,
            Booking.event_id == event_id,
            Booking.status == STATUS_CONFIRMED,
        )
    )
    held = session.scalar(
        select(func.coalesce(func.sum(Hold.tickets), 0)).where(
            Hold.user_id == user_id,
            Hold.event_id == event_id,
            Hold.status == STATUS_HELD,
        )
    )
    return int(booked or 0) + int(held or 0)


def refuse_over_account_cap(
    session: Session, *, user_id: uuid.UUID, event_id: uuid.UUID, tickets: int
) -> None:
    """Refuse an order that would take this account past the per-event ceiling."""
    ceiling = get_settings().max_tickets_per_account_per_event
    claimed = claimed_by_account(session, user_id=user_id, event_id=event_id)
    if claimed + tickets <= ceiling:
        return
    remaining = max(0, ceiling - claimed)
    raise AppError(
        "ACCOUNT_TICKET_LIMIT",
        f"One account can book up to {ceiling} seats for an event, and you already have "
        f"{claimed}. You can add {remaining} more.",
        409,
        {"requested": tickets, "already_claimed": claimed, "max": ceiling},
    )
