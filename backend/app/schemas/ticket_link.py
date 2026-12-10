"""What a ticket link request returns, and what the door sees."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class TicketLinkResponse(BaseModel):
    token: str
    expires_at: datetime


class TicketViewResponse(BaseModel):
    booking_id: uuid.UUID
    event_name: str
    venue: str
    format: str
    join_url: str | None = None
    timezone: str
    starts_at: datetime
    tickets: int
    status: str
    admitted: bool = False
