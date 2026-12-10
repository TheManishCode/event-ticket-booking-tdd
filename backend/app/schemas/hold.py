"""Request and response models for holds."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field



class HoldRequest(BaseModel):
    tickets: int = Field(ge=1, le=20)


class HoldResponse(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    tickets: int
    unit_price: Decimal
    status: str
    expires_at: datetime

    model_config = {"from_attributes": True}
