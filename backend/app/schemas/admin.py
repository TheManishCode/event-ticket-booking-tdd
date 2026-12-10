"""Response models for the administrator views."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, EmailStr


class AdminBookingResponse(BaseModel):
    """One booking, answering what happened to it and when."""

    id: uuid.UUID
    user_email: EmailStr
    tickets: int
    total_price: Decimal
    status: str
    booked_at: datetime
    cancelled_at: datetime | None = None
    # Set only when an administrator cancelled it: a customer's own cancellation
    # is already attributable to the booking's owner.
    cancelled_by: str | None = None
    admitted_at: datetime | None = None
