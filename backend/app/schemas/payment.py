"""What a provider sends to the webhook, and what it gets back."""

import uuid
from decimal import Decimal

from pydantic import BaseModel, Field


class WebhookData(BaseModel):
    booking_id: uuid.UUID | None = None
    reference: str | None = Field(default=None, max_length=128)
    amount: Decimal | None = None


class WebhookEvent(BaseModel):
    # The provider's own id: it is the idempotency key, so it is required and
    # bounded, and a body without one is not a webhook this app can accept.
    id: str = Field(min_length=1, max_length=128)
    type: str = Field(min_length=1, max_length=64)
    data: WebhookData = WebhookData()


class WebhookResponse(BaseModel):
    status: str
    duplicate: bool
