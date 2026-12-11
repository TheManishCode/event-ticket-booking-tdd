"""Hold endpoints. Registered only when HOLD_ENABLED is on."""

import uuid

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.rate_limit import booking_rate_limit
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.booking import BookingResponse
from app.schemas.hold import ConfirmRequest, HoldRequest, HoldResponse
from app.services import hold_service

router = APIRouter(tags=["holds"])


@router.post("/api/events/{event_id}/hold", response_model=HoldResponse, status_code=201)
def create_hold(
    event_id: uuid.UUID,
    payload: HoldRequest,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    _: None = Depends(booking_rate_limit),
) -> HoldResponse:
    hold = hold_service.create(
        session,
        user_id=user.id,
        event_id=event_id,
        tickets=payload.tickets,
        idempotency_key=idempotency_key,
    )
    return HoldResponse.model_validate(hold)


@router.get("/api/holds/{hold_id}", response_model=HoldResponse)
def get_hold(
    hold_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> HoldResponse:
    return HoldResponse.model_validate(hold_service.get(session, user_id=user.id, hold_id=hold_id))


@router.post("/api/holds/{hold_id}/confirm", response_model=BookingResponse, status_code=201)
def confirm_hold(
    hold_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    payload: ConfirmRequest | None = None,
    _: None = Depends(booking_rate_limit),
) -> BookingResponse:
    """Turn the hold into a booking. The response is the booking, like POST /book."""
    _, booking = hold_service.confirm(
        session,
        user_id=user.id,
        hold_id=hold_id,
        payment_method=payload.payment_method if payload else None,
    )
    return BookingResponse.model_validate(booking)


@router.post("/api/holds/{hold_id}/release", response_model=HoldResponse)
def release_hold(
    hold_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    _: None = Depends(booking_rate_limit),
) -> HoldResponse:
    return HoldResponse.model_validate(hold_service.release(session, user_id=user.id, hold_id=hold_id))
