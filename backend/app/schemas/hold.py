"""Request and response models for holds."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class HoldRequest(BaseModel):
    tickets: int = Field(ge=1)


class ConfirmRequest(BaseModel):
    """What the checkout sends when it confirms a hold.

    A card token from the provider's client SDK, never a card number: the number
    belongs to the provider's page, and this app never sees it. None means the
    provider's default instrument, which is how a demo can confirm without a
    payment form at all.
    """

    payment_method: str | None = Field(default=None, max_length=128)


class HoldResponse(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    tickets: int
    unit_price: Decimal
    status: str
    expires_at: datetime

    model_config = {"from_attributes": True}
