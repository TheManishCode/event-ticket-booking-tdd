"""Administrator actions that change a customer's booking or a seat count.

Each one writes to the change log, so a returned seat or a corrected number is
attributable to the person who did it rather than to nobody.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.errors import AppError
from app.core.security import require_admin
from app.models.booking import Booking
from app.models.user import User
from app.schemas.admin import AdminBookingResponse
from app.schemas.booking import BookingResponse
from app.services import booking_service, change_log, reconciliation, session_service

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminCancelRequest(BaseModel):
    """Why an administrator is cancelling someone else's booking."""

    reason: str = Field(min_length=3, max_length=500)


class AdminRevokeSessionsRequest(BaseModel):
    """Why an administrator is signing a customer out everywhere."""

    reason: str = Field(min_length=3, max_length=500)


class RevokedSessionsResponse(BaseModel):
    revoked: int


class ReconcileResponse(BaseModel):
    changed: bool
    available: int
    before: int


@router.get("/events/{event_id}/bookings", response_model=list[AdminBookingResponse])
def list_event_bookings(
    event_id: uuid.UUID,
    response: Response,
    limit: int = Query(50, ge=1, le=200, description="How many bookings to return."),
    offset: int = Query(0, ge=0, description="How many bookings to skip."),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> list[AdminBookingResponse]:
    """One page of an event's bookings, with what happened to each and when.

    The total goes in X-Total-Count so a caller can see there are more pages
    without asking for a count it does not need the rows for. The page size is
    capped rather than trusted: the caller chooses how much it wants, not how
    much this process builds.
    """
    rows, total = booking_service.list_for_event(session, event_id, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return [AdminBookingResponse(**row) for row in rows]


@router.post("/bookings/{booking_id}/cancel", response_model=BookingResponse)
def cancel_someone_elses_booking(
    booking_id: uuid.UUID,
    payload: AdminCancelRequest,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> Booking:
    """Return a no-show's seat to the organiser, even after the doors have opened."""
    return booking_service.cancel_as_admin(session, actor=admin, booking_id=booking_id, reason=payload.reason)


@router.post("/users/{user_id}/sessions/revoke", response_model=RevokedSessionsResponse)
def revoke_a_users_sessions(
    user_id: uuid.UUID,
    payload: AdminRevokeSessionsRequest,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> RevokedSessionsResponse:
    """Sign a customer out everywhere, and record that it was asked for.

    The support case is an account someone else is in: the customer can reset
    their own password, but if they cannot get in, the sessions are the only thing
    that can be ended from outside. Every live session goes, including the one the
    person using it holds, and the reason is written to the change log because
    signing someone out of their own account has to be attributable to a person.
    """
    user = session.get(User, user_id)
    if user is None:
        raise AppError("USER_NOT_FOUND", "That account does not exist.", 404)
    revoked = session_service.revoke_all_for_user(session, user_id=user_id)
    change_log.record(
        session,
        actor=admin,
        action="user_sessions_revoked",
        target_type="user",
        target_id=user_id,
        reason=payload.reason,
        revoked=revoked,
    )
    session.commit()
    return RevokedSessionsResponse(revoked=revoked)


@router.post("/events/{event_id}/reconcile", response_model=ReconcileResponse)
def reconcile_event_seats(
    event_id: uuid.UUID,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> ReconcileResponse:
    """Recompute an event's availability from its holds and bookings."""
    result = reconciliation.repair_availability(session, event_id=event_id, actor=admin)
    return ReconcileResponse(**result)
