"""Event request and response models."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

Category = Literal["concert", "conference", "sports", "theatre", "other"]
Format = Literal["in_person", "online"]

DEFAULT_TIMEZONE = "Asia/Kolkata"


def _stripped(value: object) -> object:
    """Text as it was meant, without the spaces around it.

    A field of nothing but spaces is empty once trimmed, which then fails the
    field's own length rule: "   " is not an event name.
    """
    return value.strip() if isinstance(value, str) else value


def _in_the_future(value: datetime | None) -> datetime | None:
    """An event that has already started cannot be created or moved there."""
    if value is None:
        return None
    moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if moment <= datetime.now(timezone.utc):
        raise ValueError("That time has already passed.")
    return value


def _known_zone(value: str | None) -> str | None:
    """Only a real IANA zone, because every displayed time depends on it."""
    if value is None:
        return None
    name = value.strip()
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"{name!r} is not a time zone this server knows.") from exc
    return name


class PlaceError(ValueError):
    """A place that does not match the format, naming the field that is wrong."""

    def __init__(self, field: str, message: str):
        self.field = field
        super().__init__(message)


def check_place(fmt: str, venue: str | None, join_url: str | None) -> None:
    """Where an event is depends on what kind of event it is.

    An event in person needs a place, because "where" is the question a customer
    asks first. An online event needs a link, because a venue name would be a
    fiction. A link on an event in person is refused rather than ignored: it is a
    sign the form and the event disagree.
    """
    if fmt == "in_person":
        if not venue:
            raise PlaceError("venue", "An event in person needs a venue.")
        if join_url:
            raise PlaceError("join_url", "A joining link is only for an online event.")
    elif not join_url:
        raise PlaceError("join_url", "An online event needs a joining link.")


class EventCreate(BaseModel):
    event_code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    venue: str = Field(default="", max_length=200)
    format: Format = "in_person"
    join_url: str | None = Field(default=None, max_length=2048)
    timezone: str = Field(default=DEFAULT_TIMEZONE, max_length=64)
    category: Category
    starts_at: datetime
    ticket_price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    seats_total: int = Field(gt=0, le=1_000_000)

    _zone_is_known = field_validator("timezone")(_known_zone)
    _text_is_trimmed = field_validator("event_code", "name", "venue", mode="before")(_stripped)
    _starts_in_the_future = field_validator("starts_at")(_in_the_future)


class EventUpdate(BaseModel):
    event_code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    venue: str | None = Field(default=None, max_length=200)
    format: Format | None = None
    join_url: str | None = Field(default=None, max_length=2048)
    timezone: str | None = Field(default=None, max_length=64)
    category: Category | None = None
    starts_at: datetime | None = None
    ticket_price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    seats_total: int | None = Field(default=None, gt=0, le=1_000_000)

    _zone_is_known = field_validator("timezone")(_known_zone)
    _text_is_trimmed = field_validator("event_code", "name", "venue", mode="before")(_stripped)
    _starts_in_the_future = field_validator("starts_at")(_in_the_future)


class AddSeatsRequest(BaseModel):
    seats: int = Field(gt=0, le=100_000)


class EventResponse(BaseModel):
    id: uuid.UUID
    event_code: str
    name: str
    venue: str
    format: str
    join_url: str | None = None
    timezone: str
    category: str
    starts_at: datetime
    ticket_price: Decimal
    seats_total: int
    seats_available: int

    model_config = {"from_attributes": True}
