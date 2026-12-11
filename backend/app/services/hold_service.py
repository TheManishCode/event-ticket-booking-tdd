"""Hold-then-confirm reservations.

The seat is taken out of inventory the moment a hold is created, using the same
conditional update a booking uses, so a hold is as safe against overselling as a
booking. What a hold adds is a deadline: if the holder does not confirm in time,
the seats go back without anyone doing anything.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.booking import STATUS_CONFIRMED, Booking
from app.models.event import Event
from app.models.hold import (
    STATUS_EXPIRED,
    STATUS_HELD,
    STATUS_RELEASED,
    Hold,
)
from app.repositories import event_repository
from app.services import payments, ticket_limits

logger = logging.getLogger("app.hold")


def _ttl() -> timedelta:
    return timedelta(minutes=get_settings().hold_ttl_minutes)


def _payment_window() -> timedelta:
    """How long a hold is kept alive while a gateway is being asked for money.

    A charge on a slow phone can easily outlast the hold that started it, and the
    failure that follows is the worst one there is: the money is taken and the
    seat has gone back to inventory. The hold is extended by this much before the
    gateway is called, and it is the same `expires_at` the reaper already reads,
    so there is no second notion of "mid-payment" to forget about.
    """
    return timedelta(minutes=get_settings().payment_window_minutes)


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
        logger.info("hold_expired hold_id=%s event_id=%s seats=%s", hold.id, hold.event_id, hold.tickets)
    if expired:
        session.flush()
    return len(expired)


def reap_expired(session: Session, *, now: datetime | None = None) -> int:
    """The reaper's entry point: expire stale holds and commit the seat returns."""
    count = expire_due(session, now=now)
    session.commit()
    return count


def find_by_idempotency_key(session: Session, user_id: uuid.UUID, key: str) -> Hold | None:
    """The hold this caller already made with this key, if any."""
    return session.scalar(
        select(Hold).where(Hold.user_id == user_id, Hold.idempotency_key == key)
    )


def create(
    session: Session,
    *,
    user_id: uuid.UUID,
    event_id: uuid.UUID,
    tickets: int,
    idempotency_key: str | None = None,
) -> Hold:
    """Take a hold, or hand back the one this key already made.

    A hold is the step that takes seats out of inventory, so a client that retries
    after a dropped response must not take a second set. The key is the caller's;
    the unique constraint on (user_id, idempotency_key) is what makes the retry
    land on the first hold even when two attempts arrive at once.
    """
    if idempotency_key:
        existing = find_by_idempotency_key(session, user_id, idempotency_key)
        if existing is not None:
            return existing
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

    ticket_limits.refuse_over_account_cap(session, user_id=user_id, event_id=event_id, tickets=tickets)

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
        idempotency_key=idempotency_key,
    )
    session.add(hold)
    try:
        session.commit()
    except IntegrityError:
        # Two attempts with one key arrived together and the constraint decided
        # which one wrote. The loser gives its seats back and answers with the
        # hold the winner made, which is what a retry is asking for.
        session.rollback()
        if idempotency_key:
            existing = find_by_idempotency_key(session, user_id, idempotency_key)
            if existing is not None:
                event_repository.return_seats(session, event_id, tickets)
                session.commit()
                return existing
        raise
    session.refresh(hold)
    return hold


def _owned_hold(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> Hold:
    hold = session.get(Hold, hold_id)
    if hold is None or hold.user_id != user_id:
        raise AppError("HOLD_NOT_FOUND", "That hold does not exist.", 404)
    return hold


def confirm(
    session: Session,
    *,
    user_id: uuid.UUID,
    hold_id: uuid.UUID,
    payment_method: str | None = None,
) -> tuple[Hold, Booking]:
    """Turn a hold into a booking, exactly once, whatever else is happening.

    The transition is one conditional UPDATE on the hold row, the same shape the
    seat decrement uses: `held` becomes `confirmed` only for the caller whose
    statement actually flips it. A second confirm finds nothing to transition and
    is refused, and because the row lock is held until commit, two confirmations
    cannot both see `held`. Releasing uses the same guard, so a confirm and a
    release racing each other produce one winner rather than a booking and a
    returned seat.
    """
    hold = _owned_hold(session, user_id=user_id, hold_id=hold_id)
    expire_due(session, event_id=hold.event_id)
    session.commit()
    session.refresh(hold)

    if hold.status == STATUS_EXPIRED:
        logger.info("hold_confirm_refused hold_id=%s reason=expired", hold_id)
        raise AppError(
            "HOLD_EXPIRED",
            "That hold expired and the seats went back. Start again to reserve them.",
            409,
        )
    if hold.status == STATUS_CONFIRMED:
        logger.info("hold_confirm_refused hold_id=%s reason=already_confirmed", hold_id)
        raise AppError("HOLD_ALREADY_CONFIRMED", "That hold is already a booking.", 409)
    if hold.status == STATUS_RELEASED:
        logger.info("hold_confirm_refused hold_id=%s reason=released", hold_id)
        raise AppError("HOLD_RELEASED", "Those seats were released, so the hold is closed.", 409)

    claimed = session.execute(
        Hold.__table__.update()
        .where(
            Hold.__table__.c.id == hold.id,
            Hold.__table__.c.status == STATUS_HELD,
            Hold.__table__.c.expires_at > _now(),
        )
        .values(status=STATUS_CONFIRMED)
        .returning(Hold.__table__.c.id)
    ).scalar_one_or_none()
    if claimed is None:
        # Someone else moved the hold between the read above and this statement.
        session.rollback()
        logger.info("hold_confirm_refused hold_id=%s reason=not_open", hold_id)
        raise AppError("HOLD_NOT_OPEN", "That hold is no longer open. Refresh to see where it stands.", 409)

    event = session.get(Event, hold.event_id)
    if event is None:
        session.rollback()
        raise AppError("EVENT_NOT_FOUND", "That event does not exist.", 404)
    if _as_utc(event.starts_at) <= _now():
        session.rollback()
        raise AppError("EVENT_PAST", "That event has already started.", 409)

    # Keep the seats out of the reaper's reach for the length of the charge. This
    # runs inside the transaction that already holds the row, so nothing can move
    # the hold between the claim and the extension.
    hold.expires_at = _now() + _payment_window()
    session.flush()

    amount = hold.unit_price * hold.tickets
    payment = payments.charge(
        payments.PaymentIntent(
            idempotency_key=f"hold:{hold.id}",
            amount=amount,
            currency=payments.CURRENCY,
            description=f"{hold.tickets} ticket(s) for {event.name}",
            payment_method=payment_method,
        )
    )
    if payment.status == payments.STATUS_DECLINED:
        # Nothing was charged, so nothing is owed: rolling back puts the hold back
        # the way it was, seats still held, and the person can try another card
        # without picking a seat again.
        session.rollback()
        logger.info("hold_confirm_refused hold_id=%s reason=payment_declined", hold_id)
        reason = payment.reason or "the card was declined"
        raise AppError(
            "PAYMENT_DECLINED",
            f"The card was declined: {reason}. Your seats are still held, so you can try "
            "another card.",
            402,
        )

    booking = Booking(
        user_id=user_id,
        event_id=hold.event_id,
        tickets=hold.tickets,
        unit_price=hold.unit_price,
        total_price=hold.unit_price * hold.tickets,
        status=STATUS_CONFIRMED,
        hold_id=hold.id,
        payment_reference=payment.reference,
    )
    session.add(booking)
    try:
        session.flush()
    except IntegrityError:
        # The unique constraint on bookings.hold_id is the backstop: even if a
        # code path is wrong later, one hold yields one booking. If the charge
        # already went through, the money has to come back in this same request:
        # a booking that does not exist must never leave a payment behind it.
        session.rollback()
        if payment.succeeded and payment.reference:
            payments.refund(payment.reference, amount)
            logger.error(
                "payment_refunded_after_failed_booking hold_id=%s payment_reference=%s "
                "amount=%s reason=booking_insert_failed",
                hold_id,
                payment.reference,
                amount,
            )
        raise AppError("HOLD_ALREADY_CONFIRMED", "That hold is already a booking.", 409) from None

    session.commit()
    session.refresh(booking)
    session.refresh(hold)
    return hold, booking


def release(session: Session, *, user_id: uuid.UUID, hold_id: uuid.UUID) -> Hold:
    """Release a hold's seats, once, and never after it became a booking."""
    hold = _owned_hold(session, user_id=user_id, hold_id=hold_id)
    if hold.status == STATUS_RELEASED:
        return hold
    if hold.status == STATUS_CONFIRMED:
        raise AppError("HOLD_ALREADY_CONFIRMED", "That hold is already a booking.", 409)
    if hold.status == STATUS_EXPIRED:
        return hold

    released = session.execute(
        Hold.__table__.update()
        .where(Hold.__table__.c.id == hold.id, Hold.__table__.c.status == STATUS_HELD)
        .values(status=STATUS_RELEASED)
        .returning(Hold.__table__.c.id)
    ).scalar_one_or_none()
    if released is None:
        session.rollback()
        session.refresh(hold)
        if hold.status == STATUS_CONFIRMED:
            raise AppError("HOLD_ALREADY_CONFIRMED", "That hold is already a booking.", 409)
        return hold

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
