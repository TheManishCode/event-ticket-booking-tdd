"""Booking request and response models."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class BookRequest(BaseModel):
    tickets: int = Field(ge=1, le=1000)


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
