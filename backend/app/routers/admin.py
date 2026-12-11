"""Administrator actions that change a customer's booking or a seat count.

Each one writes to the change log, so a returned seat or a corrected number is
attributable to the person who did it rather than to nobody.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.security import require_admin
from app.models.booking import Booking
from app.models.user import User
from app.schemas.admin import AdminBookingResponse
from app.schemas.booking import BookingResponse
from app.services import booking_service, reconciliation

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminCancelRequest(BaseModel):
    """Why an administrator is cancelling someone else's booking."""

    reason: str = Field(min_length=3, max_length=500)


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


@router.post("/events/{event_id}/reconcile", response_model=ReconcileResponse)
def reconcile_event_seats(
    event_id: uuid.UUID,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
) -> ReconcileResponse:
    """Recompute an event's availability from its holds and bookings."""
    result = reconciliation.repair_availability(session, event_id=event_id, actor=admin)
    return ReconcileResponse(**result)
