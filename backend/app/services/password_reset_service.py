"""Asking for a reset, and spending one.

The ask answers the same whether or not the address has an account, for the same
reason registration does: a different answer is a lookup for anyone who wants to
know who has an account here. The person who owns the address is the one told.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.models.password_reset import PasswordReset
from app.models.user import User
from app.repositories import user_repository
from app.services import account_guard, mail, session_service

RESET_LIFETIME_MINUTES = 30

_INVALID = ("RESET_INVALID", "That reset link is not valid, or it has expired.", 401)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def request(session: Session, *, email: str) -> None:
    """Send a reset link when the address has an account, and answer the same either way."""
    user = user_repository.get_by_email(session, email)
    if user is None:
        logging.getLogger("app.auth").info("password_reset_requested_unknown_address")
        return
    # Expired rows are dropped here rather than on a timer, because a row exists
    # only because somebody asked for a link: minting is the only moment this
    # table grows, and it is the moment worth paying for. If nobody asks again the
    # table stops growing, and the rows left in it are already dead.
    purge_expired(session)
    token = secrets.token_urlsafe(32)
    # One live link per person at a time: asking again makes the older one dead.
    # Otherwise every accepted request leaves another working link in the mailbox
    # for its full thirty minutes, and nothing ever collects the expired ones.
    # Killing the older link is easier to reason about than a sweeper, and it
    # also keeps the table from growing a row per request for ever.
    session.execute(
        update(PasswordReset)
        .where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
        .values(used_at=_now())
    )
    session.add(
        PasswordReset(
            user_id=user.id,
            token_hash=_hash(token),
            expires_at=_now() + timedelta(minutes=RESET_LIFETIME_MINUTES),
        )
    )
    session.commit()
    base = get_settings().app_base_url.rstrip("/")
    mail.get_mailer().send(
        mail.OutboundMessage(
            to=user.email,
            subject="Reset your password",
            body=(
                "Someone asked to reset the password for this address. If it was you, open "
                f"{base}/reset?token={token} within {RESET_LIFETIME_MINUTES} minutes. "
                "The link works once. If it was not you, nothing has changed and you can "
                "ignore this message."
            ),
        )
    )
    logging.getLogger("app.auth").info("password_reset_requested")


def confirm(session: Session, *, token: str, password: str) -> User:
    """Spend a reset link: new password, and every other session ends."""
    row = session.scalar(select(PasswordReset).where(PasswordReset.token_hash == _hash(token)))
    if row is None or row.used_at is not None:
        raise AppError(*_INVALID)
    if row.expires_at <= _now():
        raise AppError(*_INVALID)
    user = session.get(User, row.user_id)
    if user is None:
        raise AppError(*_INVALID)
    user.password_hash = hash_password(password)
    row.used_at = _now()
    session.commit()
    # A reset proves the mailbox, which is the way back from the sign-in ceiling:
    # the account opens again, and the authenticator it was locked on is gone, so
    # the person enrols a new one rather than restoring one somebody was guessing.
    account_guard.unlock(session, user=user)
    # A reset is the one moment to assume the old password was the problem: every
    # session it opened ends, so a thief with a live token is signed out too.
    session_service.revoke_all_for_user(session, user_id=user.id)
    logging.getLogger("app.auth").info("password_reset_confirmed user_id=%s", user.id)
    return user


def purge_expired(session: Session) -> int:
    """Drop expired rows. Called on every mint, which is when the table grows."""
    cutoff = _now()
    rows = session.scalars(
        select(PasswordReset).where(PasswordReset.expires_at <= cutoff)
    ).all()
    for row in rows:
        session.delete(row)
    session.commit()
    return len(rows)
