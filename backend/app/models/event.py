"""Events that tickets are sold for."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

CATEGORIES = ("concert", "conference", "sports", "theatre", "other")
FORMATS = ("in_person", "online")


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("seats_available >= 0", name="ck_events_seats_available_non_negative"),
        CheckConstraint("seats_available <= seats_total", name="ck_events_seats_within_total"),
        CheckConstraint("seats_total > 0", name="ck_events_seats_total_positive"),
        CheckConstraint("ticket_price >= 0", name="ck_events_price_non_negative"),
        CheckConstraint(
            "category in ('concert','conference','sports','theatre','other')",
            name="ck_events_category_known",
        ),
        CheckConstraint(
            "format in ('in_person','online')", name="ck_events_format_known"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    event_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    venue: Mapped[str] = mapped_column(String(200), nullable=False)
    # An event is either somewhere or somewhere online, and the first time one is
    # online a venue-only schema would have to be given a fake address.
    format: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="in_person"
    )
    join_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    # A venue name is not a time zone. Every public time is shown in the event's
    # own zone, so the zone is data on the event rather than a guess from the
    # venue string or a constant in the frontend.
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="Asia/Kolkata"
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ticket_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    seats_total: Mapped[int] = mapped_column(Integer, nullable=False)
    seats_available: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
