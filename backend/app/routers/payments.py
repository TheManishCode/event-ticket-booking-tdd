"""The endpoint a payment provider calls back on.

Everything here is written for a caller this app did not invite: the body is read
raw so the signature covers the bytes that arrived, the signature is checked
before anything is parsed, and the provider's event id makes a repeat a no-op.
"""

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.models.booking import Booking
from app.models.payment_webhook_event import PaymentWebhookEvent
from app.schemas.payment import WebhookEvent, WebhookResponse
from app.services import webhook_signature

router = APIRouter(tags=["payments"])

SIGNATURE_HEADER = "X-Simulated-Signature"


@router.post("/api/payments/webhook", response_model=WebhookResponse)
async def receive_webhook(request: Request, session: Session = Depends(get_session)) -> WebhookResponse:
    """Record one event, once, and apply what it says.

    Not metered per caller: a provider's retries are legitimate traffic from
    addresses this app does not control, and the signature is what stands in for
    a rate limit here. The body size limit bounds the work a caller can ask for.
    """
    raw = await request.body()
    settings = get_settings()
    if not webhook_signature.verify(
        settings.payment_webhook_secret, request.headers.get(SIGNATURE_HEADER, ""), raw
    ):
        logging.getLogger("app.payments").warning("webhook_signature_invalid")
        raise AppError(
            "webhook_signature_invalid", "That webhook did not come from the provider.", 400
        )

    event = WebhookEvent.model_validate_json(raw)
    session.add(
        PaymentWebhookEvent(
            event_id=event.id,
            event_type=event.type,
            booking_id=event.data.booking_id,
            reference=event.data.reference,
            amount=event.data.amount,
        )
    )
    try:
        session.commit()
    except IntegrityError:
        # The id is the primary key, so this is the provider retrying an event
        # that has already been handled. Answer 200: a retry that is told it
        # failed will be retried again.
        session.rollback()
        logging.getLogger("app.payments").info(
            "webhook_duplicate event_id=%s type=%s", event.id, event.type
        )
        return WebhookResponse(status="ok", duplicate=True)

    _apply(session, event)
    logging.getLogger("app.payments").info(
        "webhook_received event_id=%s type=%s", event.id, event.type
    )
    return WebhookResponse(status="ok", duplicate=False)


def _apply(session: Session, event: WebhookEvent) -> None:
    """What an event means for a booking, when it means anything.

    The demo's checkout is synchronous: the charge answers inside the confirm
    request, so most events arrive to confirm what the app already knows. The one
    case worth handling is a booking whose reference is missing, which is what a
    real provider's asynchronous confirmation would fill in.
    """
    booking_id = event.data.booking_id
    if booking_id is None:
        return
    booking = session.get(Booking, booking_id)
    if booking is None:
        logging.getLogger("app.payments").warning(
            "webhook_unknown_booking event_id=%s booking_id=%s", event.id, booking_id
        )
        return
    if event.type == "payment.succeeded" and not booking.payment_reference and event.data.reference:
        booking.payment_reference = event.data.reference
        session.commit()
