"""Booking rules: take seats atomically, cancel safely, keep the price paid."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.booking import STATUS_CANCELLED, STATUS_CONFIRMED, Booking
from app.models.event import Event
from app.models.user import User
from app.repositories import booking_repository, event_repository
from app.services import change_log, hold_service, payments, ticket_limits

logger = logging.getLogger("app.booking")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def book(
    session: Session,
    *,
    user_id: uuid.UUID,
    event_id: uuid.UUID,
    tickets: int,
    idempotency_key: str | None = None,
) -> Booking:
    """Book tickets for an event, or explain precisely why that is not possible."""
    _refuse_too_many(tickets)

    # Seats held by a checkout that ran out of time belong back in inventory, and
    # the next person to try is the natural moment to notice. Idempotent.
    hold_service.expire_due(session, event_id=event_id)

    if idempotency_key:
        existing = booking_repository.find_by_idempotency_key(session, user_id, idempotency_key)
        if existing is not None:
            return existing

    event = event_repository.get(session, event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)

    ticket_limits.refuse_over_account_cap(session, user_id=user_id, event_id=event_id, tickets=tickets)

    remaining = event_repository.decrement_seats(session, event_id, tickets)
    if remaining is None:
        session.rollback()
        raise _booking_conflict(session, event_id, tickets)

    booking = booking_repository.create(
        session,
        user_id=user_id,
        event_id=event_id,
        tickets=tickets,
        unit_price=event.ticket_price,
        total_price=event.ticket_price * tickets,
        status=STATUS_CONFIRMED,
        idempotency_key=idempotency_key,
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if idempotency_key:
            existing = booking_repository.find_by_idempotency_key(session, user_id, idempotency_key)
            if existing is not None:
                return existing
        raise
    session.refresh(booking)
    logger.info(
        "booking_created booking_id=%s event_id=%s tickets=%s total=%s",
        booking.id,
        booking.event_id,
        booking.tickets,
        booking.total_price,
    )
    return booking


def _seats_left_message(seats: int) -> str:
    """Say how many are left in words a person would use."""
    if seats == 0:
        return "This event is sold out."
    if seats == 1:
        return "Only 1 seat is left for this event."
    return f"Only {seats} seats are left for this event."


def _refuse_too_many(tickets: int) -> None:
    """The ceiling is a server rule, not a dialog hint a direct call can ignore."""
    ceiling = get_settings().max_tickets_per_booking
    if tickets > ceiling:
        raise AppError(
            "TOO_MANY_TICKETS",
            f"You can book up to {ceiling} seats at a time.",
            400,
            {"requested": tickets, "max": ceiling},
        )


def _booking_conflict(session: Session, event_id: uuid.UUID, tickets: int) -> AppError:
    """Work out which guard the conditional update tripped."""
    event = event_repository.get(session, event_id)
    if event is None:
        return AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    if event.starts_at <= _now():
        return AppError("EVENT_PAST", "That event has already started.", 409)
    return AppError(
        "INSUFFICIENT_SEATS",
        _seats_left_message(event.seats_available),
        409,
        {"requested": tickets, "available": event.seats_available},
    )


def cancel(session: Session, *, user_id: uuid.UUID, booking_id: uuid.UUID) -> Booking:
    """Cancel a booking the caller owns, before the event starts, exactly once."""
    booking = booking_repository.get_for_update(session, booking_id)
    if booking is None:
        raise AppError("BOOKING_NOT_FOUND", "That booking does not exist.", 404)
    if booking.user_id != user_id:
        raise AppError("NOT_BOOKING_OWNER", "Only the person who booked can cancel it.", 403)
    if booking.status == STATUS_CANCELLED:
        raise AppError("ALREADY_CANCELLED", "That booking was already cancelled.", 409)

    event = session.get(Event, booking.event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    if event.starts_at <= _now():
        raise AppError("EVENT_STARTED", "That event has already started.", 409)

    booking.status = STATUS_CANCELLED
    booking.cancelled_at = _now()
    event_repository.return_seats(session, event.id, booking.tickets)
    session.commit()
    session.refresh(booking)
    # Money moves after the cancellation is committed, and only for a booking that
    # was actually paid for. The order matters: the seat is the customer's to get
    # back whatever the gateway does, so a refund that cannot be made must not
    # hold the cancellation hostage. It is recorded and logged instead.
    _refund_if_paid(booking)
    return booking


def _refund_if_paid(booking: Booking) -> None:
    """Give the money back through the seam, and say plainly when it did not work.

    Three outcomes, all of them written down:
    - nothing to refund: the booking carries no payment reference, because no
      provider was configured when it was made. Logged at info; no money moved and
      none is owed by this app.
    - refunded: the seam accepted it. The reference is logged.
    - refused or failed: the gateway declined, or raised. The cancellation stands,
      the seat is already back, and this logs at error with the amount and the
      reference so the money owed is findable rather than lost in a dropped
      response. A retry is a support action against that log line, not a second
      cancel: cancelling again answers ALREADY_CANCELLED.
    """
    reference = booking.payment_reference
    if not reference:
        logger.info("refund_not_needed booking_id=%s reason=not_paid_through_a_gateway", booking.id)
        return
    amount = booking.total_price
    try:
        result = payments.refund(reference, amount)
    except Exception:  # noqa: BLE001 - a refund that raised is a refund that did not happen
        logger.exception("refund_failed booking_id=%s reference=%s amount=%s", booking.id, reference, amount)
        return
    if result.reference is None:
        logger.error(
            "refund_failed booking_id=%s reference=%s amount=%s reason=%s",
            booking.id,
            reference,
            amount,
            result.reason or "no reference returned",
        )
        return
    logger.info(
        "refund_made booking_id=%s reference=%s amount=%s refund_reference=%s",
        booking.id,
        reference,
        amount,
        result.reference,
    )


def cancel_as_admin(session: Session, *, actor: User, booking_id: uuid.UUID, reason: str) -> Booking:
    """Cancel someone else's booking, including after the event has started.

    A customer cancelling after the doors open would be erasing the record that
    they did not turn up, so only an administrator can do it: the seat comes back
    to the organiser, and the action is written to the change log with the numbers,
    because a returned seat after the start has to be attributable to a person.
    """
    booking = booking_repository.get_for_update(session, booking_id)
    if booking is None:
        raise AppError("BOOKING_NOT_FOUND", "That booking does not exist.", 404)
    if booking.status == STATUS_CANCELLED:
        raise AppError("ALREADY_CANCELLED", "That booking was already cancelled.", 409)

    event = session.get(Event, booking.event_id)
    if event is None:
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)

    started = event.starts_at <= _now()
    before = event.seats_available
    booking.status = STATUS_CANCELLED
    booking.cancelled_at = _now()
    event_repository.return_seats(session, event.id, booking.tickets)
    change_log.record(
        session,
        actor=actor,
        action="booking_cancelled_by_admin",
        target_type="booking",
        target_id=booking.id,
        event_id=str(event.id),
        tickets=booking.tickets,
        seats_before=before,
        seats_after=before + booking.tickets,
        event_had_started=started,
        reason=reason,
    )
    session.commit()
    session.refresh(booking)
    return booking


def list_for_user(session: Session, user_id: uuid.UUID) -> list[Booking]:
    return booking_repository.list_for_user(session, user_id)


def list_for_event(
    session: Session, event_id: uuid.UUID, *, limit: int = 50, offset: int = 0
) -> tuple[list[dict[str, object]], int]:
    """A page of one event's bookings, with what happened to each and when.

    The question a support conversation starts with is what happened to this
    booking, so this answers it in one row: its status, when it was made, when it
    was cancelled and by whom, and whether its ticket was ever admitted.

    It answers a page at a time, and says how many there are in total, because a
    popular event has thousands of bookings and a caller that asked for a list
    without saying how long got all of them in one response. The follow-up
    lookups (who cancelled it, whether it was admitted) run only for the rows on
    the page, so the cost of a page does not grow with the size of the event.
    """
    from sqlalchemy import func, select

    from app.models.change_log import ChangeLog
    from app.models.ticket_link import TicketLink
    from app.models.user import User as UserModel

    total = session.scalar(
        select(func.count()).select_from(Booking).where(Booking.event_id == event_id)
    )
    rows = session.execute(
        select(Booking, UserModel.email)
        .join(UserModel, UserModel.id == Booking.user_id)
        .where(Booking.event_id == event_id)
        # Ordered by the moment of booking and then by id, so two bookings made in
        # the same instant cannot swap places between one page and the next.
        .order_by(Booking.booked_at, Booking.id)
        .limit(limit)
        .offset(offset)
    ).all()
    if not rows:
        return [], int(total or 0)

    ids = [booking.id for booking, _ in rows]
    cancelled_by = {
        entry.target_id: entry.actor_email
        for entry in session.scalars(
            select(ChangeLog).where(
                ChangeLog.action == "booking_cancelled_by_admin", ChangeLog.target_id.in_(ids)
            )
        )
    }
    admitted = dict(
        session.execute(
            select(TicketLink.booking_id, func.max(TicketLink.used_at))
            .where(TicketLink.booking_id.in_(ids))
            .group_by(TicketLink.booking_id)
        ).all()
    )
    page = [
        {
            "id": booking.id,
            "user_email": email,
            "tickets": booking.tickets,
            "total_price": booking.total_price,
            "status": booking.status,
            "booked_at": booking.booked_at,
            "cancelled_at": booking.cancelled_at,
            "cancelled_by": cancelled_by.get(booking.id),
            "admitted_at": admitted.get(booking.id),
        }
        for booking, email in rows
    ]
    return page, int(total or 0)
