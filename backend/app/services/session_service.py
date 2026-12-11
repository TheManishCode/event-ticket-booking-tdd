"""Issue, rotate and revoke the server-side half of a sign-in."""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.auth_session import AuthSession


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_refresh(token: str) -> str:
    """Store a digest, never the token: a database copy must not be a key."""
    return hashlib.sha256(token.encode()).hexdigest()


def start(
    session: Session, *, user_id: uuid.UUID, second_factor_proved: bool = False
) -> AuthSession:
    """Open a session; the refresh token it is keyed on is attached next.

    `second_factor_proved` is the caller saying the sign-in passed a second factor.
    It is a fact about this session, not about the account: an account with a
    factor on still gets a session that has proved nothing when the password alone
    opened it, and the admin routes read that.
    """
    record = AuthSession(
        user_id=user_id,
        expires_at=_now() + timedelta(minutes=get_settings().refresh_token_minutes),
        mfa_verified_at=_now() if second_factor_proved else None,
    )
    session.add(record)
    session.flush()
    return record


def store_refresh(session: Session, session_id: uuid.UUID, refresh_token: str) -> None:
    """Key the session on the refresh token that is about to be handed out."""
    record = session.get(AuthSession, session_id)
    if record is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    record.refresh_hash = hash_refresh(refresh_token)
    session.commit()


def mark_verified(session: Session, session_id: uuid.UUID) -> None:
    """Record that this session has just proved a second factor."""
    record = session.get(AuthSession, session_id)
    if record is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    if record.mfa_verified_at is None:
        record.mfa_verified_at = _now()
        session.commit()


def live(session: Session, session_id: uuid.UUID) -> AuthSession | None:
    """The session behind an access token, if it is still allowed to act."""
    record = session.get(AuthSession, session_id)
    if record is None or record.revoked_at is not None or _as_utc(record.expires_at) <= _now():
        return None
    return record


def rotate(session: Session, *, refresh_token: str, new_refresh_token: str) -> AuthSession:
    """Trade one refresh token for the next, and notice a copied one being replayed."""
    presented = hash_refresh(refresh_token)
    record = session.scalar(select(AuthSession).where(AuthSession.refresh_hash == presented))
    if record is None:
        # A token that used to be current on a live session means someone kept a
        # copy: the safe answer is to end that session rather than reissue.
        stale = session.scalar(select(AuthSession).where(AuthSession.previous_hash == presented))
        if stale is not None and stale.revoked_at is None:
            stale.revoked_at = _now()
            session.commit()
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    if record.revoked_at is not None or _as_utc(record.expires_at) <= _now():
        raise AppError("TOKEN_EXPIRED", "Your session has expired. Please sign in again.", 401)

    record.previous_hash = presented
    record.refresh_hash = hash_refresh(new_refresh_token)
    record.last_used_at = _now()
    record.expires_at = _now() + timedelta(minutes=get_settings().refresh_token_minutes)
    session.commit()
    return record


def revoke_all_for_user(session: Session, *, user_id: uuid.UUID) -> int:
    """End every session a user has, which is what a password reset has to do."""
    rows = session.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    ).all()
    moment = _now()
    for row in rows:
        row.revoked_at = moment
    session.commit()
    return len(rows)


def revoke_others(session: Session, *, user_id: uuid.UUID, keep_session_id: uuid.UUID) -> int:
    """End every session on the account except this one, and say how many ended."""
    now = _now()
    ended = 0
    for record in session.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    ):
        if record.id == keep_session_id:
            continue
        record.revoked_at = now
        ended += 1
    session.commit()
    return ended


def revoke(session: Session, session_id: uuid.UUID) -> None:
    record = session.get(AuthSession, session_id)
    if record is not None and record.revoked_at is None:
        record.revoked_at = _now()
        session.commit()


def revoke_by_refresh_token(session: Session, refresh_token: str) -> None:
    presented = hash_refresh(refresh_token)
    record = session.scalar(select(AuthSession).where(AuthSession.refresh_hash == presented))
    if record is not None:
        revoke(session, record.id)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
