"""Event request and response models."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["concert", "conference", "sports", "theatre", "other"]


class EventCreate(BaseModel):
    event_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    venue: str = Field(min_length=1, max_length=200)
    category: Category
    starts_at: datetime
    ticket_price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    seats_total: int = Field(gt=0, le=1_000_000)


class EventUpdate(BaseModel):
    event_code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    venue: str | None = Field(default=None, min_length=1, max_length=200)
    category: Category | None = None
    starts_at: datetime | None = None
    ticket_price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    seats_total: int | None = Field(default=None, gt=0, le=1_000_000)


class AddSeatsRequest(BaseModel):
    seats: int = Field(gt=0, le=100_000)


class EventResponse(BaseModel):
    id: uuid.UUID
    event_code: str
    name: str
    venue: str
    category: str
    starts_at: datetime
    ticket_price: Decimal
    seats_total: int
    seats_available: int

    model_config = {"from_attributes": True}
