"""User accounts and the two roles the API recognises."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

ROLE_USER = "user"
ROLE_ADMIN = "admin"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=ROLE_USER)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # The shared secret behind the authenticator app, base32. It is set when a
    # setup is started and only means anything once mfa_enabled_at is set, so a
    # half-finished setup cannot lock anybody out.
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set when consecutive failed sign-ins reach the ceiling. It does not lock the
    # password and it does not silently fall back to password-only: it means the
    # authenticator has to be proved again by a person who can read the mailbox,
    # which is what the reset link does.
    mfa_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The last thirty-second step a code was accepted for. A code that arrives
    # twice is a code someone watched go past, so the second arrival is refused.
    totp_last_counter: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    @property
    def mfa_enabled(self) -> bool:
        """Is two-step sign-in on for this account?"""
        return self.mfa_enabled_at is not None
