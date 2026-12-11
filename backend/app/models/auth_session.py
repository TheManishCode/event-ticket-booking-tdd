"""Server-side sessions, so a token can be revoked rather than outlived."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AuthSession(Base):
    """One signed-in device.

    The refresh token is stored as a hash, and rotating it replaces the hash in
    place: presenting the previous one means the token was copied, so the whole
    session is revoked rather than quietly reissued.
    """

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False, index=True)
    # Nullable only between creating the row and attaching the token it will be
    # keyed on; a session with no hash yet cannot be refreshed into.
    refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    previous_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When this session proved a second factor. Set only by the challenge endpoint
    # and by enrolling one, never by a plain password sign-in: an administrator's
    # rights hang off this column, so it has to mean "this session proved it",
    # which is a fact about the session and not a flag on the account.
    mfa_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
