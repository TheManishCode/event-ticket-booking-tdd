"""Booking request and response models."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class BookRequest(BaseModel):
    # Zero and negative are refused here; the ceiling lives in the service so the
    # caller gets a sentence rather than a schema error.
    tickets: int = Field(ge=1)


class BookingResponse(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    tickets: int
    unit_price: Decimal
    total_price: Decimal
    status: str
    booked_at: datetime
    cancelled_at: datetime | None = None

    model_config = {"from_attributes": True}
