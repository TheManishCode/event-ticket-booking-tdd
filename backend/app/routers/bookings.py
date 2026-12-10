"""Booking endpoints: book a seat, list my bookings, cancel one."""

import uuid

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.rate_limit import booking_rate_limit
from app.core.security import get_current_user
from app.models.booking import Booking
from app.models.user import User
from app.schemas.booking import BookingResponse, BookRequest
from app.services import booking_service

router = APIRouter(tags=["bookings"])


@router.post("/api/events/{event_id}/book", response_model=BookingResponse, status_code=201)
def book(
    event_id: uuid.UUID,
    payload: BookRequest,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    _: None = Depends(booking_rate_limit),
) -> Booking:
    return booking_service.book(
        session,
        user_id=user.id,
        event_id=event_id,
        tickets=payload.tickets,
        idempotency_key=idempotency_key,
    )


@router.get("/api/bookings/me", response_model=list[BookingResponse])
def my_bookings(
    session: Session = Depends(get_session), user: User = Depends(get_current_user)
) -> list[Booking]:
    return booking_service.list_for_user(session, user.id)


@router.post("/api/bookings/{booking_id}/cancel", response_model=BookingResponse)
def cancel_booking(
    booking_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Booking:
    return booking_service.cancel(session, user_id=user.id, booking_id=booking_id)
