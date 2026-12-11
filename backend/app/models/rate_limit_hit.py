"""One metered request, kept in the database so every process counts it.

A budget counted in a process's memory is a budget per process: run two of them
and a caller gets two budgets, in an order nobody can predict. These rows are the
shared record instead, and a window is a count over the rows newer than its start.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class RateLimitHit(Base):
    __tablename__ = "rate_limit_hits"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # The limiter's name and the caller's key, together, so two budgets never
    # share a row by accident.
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    hit_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("ix_rate_limit_hits_key_hit_at", "key", "hit_at"),)
