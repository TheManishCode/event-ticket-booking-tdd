"""A short-lived reservation of seats, waiting to become a booking."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

STATUS_HELD = "held"
STATUS_CONFIRMED = "confirmed"
STATUS_RELEASED = "released"
STATUS_EXPIRED = "expired"


class Hold(Base):
    """Seats taken out of inventory until the holder confirms or time runs out.

    The link to the booking lives on `bookings.hold_id`, which is unique, so the
    two tables do not point at each other: a circular foreign key cannot be
    ordered for a restore or a truncate, and one direction is enough.
    """

    __tablename__ = "holds"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_holds_user_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    tickets: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(16), default=STATUS_HELD, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # The caller's retry key, the same shape a booking carries. A hold that is
    # retried after a dropped response must not take the seats twice, and the
    # unique constraint is what makes the second attempt land on the first hold.
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
