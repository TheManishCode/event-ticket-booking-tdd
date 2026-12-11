"""Single-use admission links.

A link is a JWE compact token: `dir` key management with A256GCM content
encryption (both Recommended by RFC 7518), so the booking id, the event and the
seat count travel encrypted rather than merely signed. The `jti` claim is
recorded when the link is issued and consumed with a single conditional UPDATE,
which is what makes it single use even when two requests arrive together.

Keys rotate: `TICKET_LINK_KEY` signs new links, `TICKET_LINK_KEY_PREVIOUS`
keeps verifying links issued before the rotation until they expire.
"""

import base64
import hashlib
import json
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from jwcrypto import jwe, jwk
from jwcrypto.common import JWException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.booking import STATUS_CONFIRMED, Booking
from app.models.event import Event
from app.models.ticket_link import TicketLink

ALGORITHM = "dir"
ENCRYPTION = "A256GCM"
AUDIENCE = "ticket-link"


@dataclass(frozen=True)
class IssuedLink:
    token: str
    expires_at: datetime


@dataclass(frozen=True)
class TicketView:
    booking_id: uuid.UUID
    event_name: str
    venue: str
    format: str
    join_url: str | None
    timezone: str
    starts_at: datetime
    tickets: int
    status: str
    admitted: bool = False


def _decode_key(raw: str) -> bytes:
    padded = raw + "=" * (-len(raw) % 4)
    try:
        key = base64.urlsafe_b64decode(padded)
    except (ValueError, TypeError) as error:
        raise AppError(
            "ticket_link_misconfigured", "The ticket link key is not valid base64.", 500
        ) from error
    if len(key) != 32:
        raise AppError(
            "ticket_link_misconfigured",
            "The ticket link key must be 32 bytes for A256GCM.",
            500,
        )
    return key


def _keyring() -> list[tuple[str, jwk.JWK]]:
    """Current key first, then the previous one, each with a stable key id."""
    settings = get_settings()
    ring: list[tuple[str, jwk.JWK]] = []
    for raw in (settings.ticket_link_key, settings.ticket_link_key_previous):
        if not raw:
            continue
        key = _decode_key(raw)
        kid = hashlib.sha256(key).hexdigest()[:16]
        ring.append((kid, jwk.JWK(kty="oct", k=base64.urlsafe_b64encode(key).decode().rstrip("="))))
    if not ring:
        raise AppError(
            "ticket_link_misconfigured",
            "TICKET_LINK_KEY is not configured, so links cannot be issued or verified.",
            500,
        )
    return ring


logger = logging.getLogger("app.ticket")


def _as_utc(value: datetime) -> datetime:
    """PostgreSQL returns aware datetimes; be explicit so comparisons cannot lie."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue(session: Session, *, booking_id: uuid.UUID, ttl_minutes: int | None = None) -> IssuedLink:
    """Issue one link for one booking."""
    booking = session.get(Booking, booking_id)
    if booking is None:
        raise AppError("booking_not_found", "That booking does not exist.", 404)
    if booking.status != STATUS_CONFIRMED:
        raise AppError("booking_cancelled", "A cancelled booking cannot be admitted.", 409)

    # Minting a pass for an event that has already begun hands the customer
    # something that cannot be used, and they only find out at the gate. Refuse it
    # here, in the same words the door uses, so the two never disagree.
    event = session.get(Event, booking.event_id)
    if event is not None and _as_utc(event.starts_at) <= _now():
        logger.info("ticket_link_refused booking_id=%s reason=event_started", booking.id)
        raise AppError(
            "event_started",
            "This event has already started, so the ticket cannot be admitted.",
            409,
        )

    settings = get_settings()
    kid, key = _keyring()[0]
    issued_at = _now()
    if ttl_minutes is not None:
        # An explicit lifetime is the caller's business: the admin path and the
        # tests both use it to mint a link that is deliberately short-lived.
        expires_at = issued_at + timedelta(minutes=ttl_minutes)
    else:
        # Otherwise the pass lives to the event, not to a flat week. A flat week
        # expired a ticket for a concert three weeks away while its owner was
        # still holding a confirmed booking, and the door refused a ticket that
        # was bought and paid for. The event's own start is the only moment this
        # link stops being useful.
        expires_at = _as_utc(event.starts_at) if event is not None else (
            issued_at + timedelta(minutes=settings.ticket_link_minutes)
        )
    jti = secrets.token_urlsafe(16)

    claims = {
        "jti": jti,
        "bid": str(booking.id),
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "aud": AUDIENCE,
    }
    protected = json.dumps({"alg": ALGORITHM, "enc": ENCRYPTION, "kid": kid, "cty": "JWT"})
    envelope = jwe.JWE(json.dumps(claims).encode(), protected=protected)
    envelope.add_recipient(key)
    token = envelope.serialize(compact=True)

    session.add(TicketLink(jti=jti, booking_id=booking.id, expires_at=expires_at))
    session.commit()
    return IssuedLink(token=token, expires_at=expires_at)


def _decrypt(token: str) -> dict:
    """Decrypt and validate the envelope, then the claims."""
    parts = token.split(".")
    if len(parts) != 5:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    try:
        header = json.loads(base64.urlsafe_b64decode(parts[0] + "=" * (-len(parts[0]) % 4)))
    except (ValueError, TypeError) as error:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400) from error

    # Never let the token choose the algorithm: only the two we issue are accepted.
    if header.get("alg") != ALGORITHM or header.get("enc") != ENCRYPTION:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)

    candidates = _keyring()
    candidates.sort(key=lambda item: item[0] != header.get("kid"))
    payload = None
    for _, key in candidates:
        try:
            envelope = jwe.JWE()
            envelope.deserialize(token, key=key)
            payload = envelope.payload
            break
        except (JWException, ValueError, KeyError):
            continue
    if payload is None:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)

    try:
        claims = json.loads(payload)
    except ValueError as error:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400) from error

    if claims.get("aud") != AUDIENCE or not claims.get("jti") or not claims.get("bid"):
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    if int(claims.get("exp", 0)) <= int(_now().timestamp()):
        raise AppError("ticket_link_expired", "That ticket link has expired.", 410)
    return claims


def describe(session: Session, token: str) -> TicketView:
    """What the pass says, without spending it.

    A GET must not consume a credential: link previews, chat unfurls and browser
    prefetchers all issue GETs for a URL the moment it is pasted somewhere, and
    any of them would burn the ticket before the person holding it opened it.
    """
    claims = _decrypt(token)
    link = session.get(TicketLink, claims["jti"])
    if link is None:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    booking = session.get(Booking, link.booking_id)
    if booking is None:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    event = session.get(Event, booking.event_id)
    return TicketView(
        booking_id=booking.id,
        event_name=event.name if event else "",
        venue=event.venue if event else "",
        format=event.format if event else "in_person",
        join_url=event.join_url if event else None,
        timezone=event.timezone if event else "Asia/Kolkata",
        starts_at=event.starts_at if event else booking.booked_at,
        tickets=booking.tickets,
        status=booking.status,
        admitted=link.used_at is not None,
    )


def _refuse_if_not_admittable(booking: Booking, event: Event | None) -> None:
    """A door may not admit a booking that no longer entitles anyone to entry.

    A cancelled or refunded booking has its seat back on sale, and an event that
    has started is over. Both are checked before the link is spent, so a refused
    admission does not burn the link either.
    """
    if booking.status != STATUS_CONFIRMED:
        logger.info(
            "ticket_refused booking_id=%s reason=booking_cancelled status=%s",
            booking.id,
            booking.status,
        )
        raise AppError(
            "booking_cancelled",
            "This booking was cancelled, so it cannot admit anyone.",
            409,
        )
    if event is not None and _as_utc(event.starts_at) <= _now():
        logger.info("ticket_refused booking_id=%s reason=event_started", booking.id)
        raise AppError(
            "event_started",
            "This event has already started, so the ticket cannot be admitted.",
            409,
        )


def consume(session: Session, token: str) -> TicketView:
    """Mark the link used and return what the door needs to see."""
    claims = _decrypt(token)
    jti = claims["jti"]

    link = session.get(TicketLink, jti)
    if link is not None:
        existing = session.get(Booking, link.booking_id)
        if existing is not None:
            _refuse_if_not_admittable(existing, session.get(Event, existing.event_id))

    consumed = session.execute(
        update(TicketLink)
        .where(TicketLink.jti == jti, TicketLink.used_at.is_(None))
        .values(used_at=func.now())
        .returning(TicketLink.booking_id)
    ).first()
    if consumed is None:
        known = session.get(TicketLink, jti)
        if known is not None and known.used_at is not None:
            raise AppError("ticket_link_used", "That ticket link has already been used.", 410)
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    session.commit()

    booking = session.get(Booking, consumed.booking_id)
    if booking is None:
        raise AppError("ticket_link_invalid", "That ticket link is not readable.", 400)
    event = session.get(Event, booking.event_id)
    return TicketView(
        booking_id=booking.id,
        event_name=event.name if event else "",
        venue=event.venue if event else "",
        format=event.format if event else "in_person",
        join_url=event.join_url if event else None,
        timezone=event.timezone if event else "Asia/Kolkata",
        starts_at=event.starts_at if event else booking.booked_at,
        tickets=booking.tickets,
        status=booking.status,
        admitted=True,
    )


def issue_for_owner(session: Session, *, user_id: uuid.UUID, booking_id: uuid.UUID) -> IssuedLink:
    """Only the person who booked may mint a link, and a stranger learns nothing."""
    booking = session.scalar(select(Booking).where(Booking.id == booking_id, Booking.user_id == user_id))
    if booking is None:
        raise AppError("booking_not_found", "That booking does not exist.", 404)
    if booking.status != STATUS_CONFIRMED:
        raise AppError(
            "booking_cancelled",
            "This booking was cancelled, so there is nothing to admit.",
            409,
        )
    return issue(session, booking_id=booking.id)
