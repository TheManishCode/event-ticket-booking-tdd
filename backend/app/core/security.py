"""Password hashing, JWT issuing and the auth dependencies."""

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.models.user import ROLE_ADMIN, User

logger = logging.getLogger("app.security")

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"
# Issued once a password is known to be right and a second factor is still owed.
# It is not a session: it can only be spent at the challenge endpoint, and only
# for a few minutes.
TOKEN_TYPE_MFA = "mfa_challenge"
MFA_CHALLENGE_MINUTES = 5
REQUIRED_CLAIMS = ["exp", "iat", "sub", "type"]

# RFC 9106 second recommended option: Argon2id, t=3, p=4 lanes, m=64 MiB,
# 16-byte salt and a 32-byte tag. Pinned here so a library default change cannot
# quietly weaken the hash.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4, hash_len=32, salt_len=16)
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError):
        return False


@lru_cache
def dummy_password_hash() -> str:
    """A real Argon2 hash to verify against when the account does not exist.

    Verifying something keeps the failure path as slow as a wrong password, so
    response time does not reveal which emails are registered.
    """
    return _hasher.hash("timing-equalisation-placeholder")


def password_fingerprint(user: User) -> str:
    """A short digest of the current password hash, to notice a change of password.

    A reset must end everything the old password could reach, including a
    two-step receipt issued moments before it. Comparing this digest says that
    exactly, with no reliance on a clock: token times are whole seconds, and two
    events in the same second would otherwise compare equal.
    """
    return hashlib.sha256(user.password_hash.encode("utf-8")).hexdigest()[:16]


def _issue(
    user: User,
    token_type: str,
    minutes: int,
    session_id: uuid.UUID | None = None,
    extra: dict | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "type": token_type,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "jti": uuid.uuid4().hex,
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(user: User, session_id: uuid.UUID | None = None) -> str:
    return _issue(user, TOKEN_TYPE_ACCESS, get_settings().access_token_minutes, session_id)


def create_refresh_token(user: User, session_id: uuid.UUID | None = None) -> str:
    return _issue(user, TOKEN_TYPE_REFRESH, get_settings().refresh_token_minutes, session_id)


def create_mfa_challenge_token(user: User) -> str:
    """The short-lived receipt for a correct password on an account with two-step on.

    It carries a digest of the password it was issued for, so a reset in the
    meantime makes it worthless even if it has not expired yet.
    """
    return _issue(
        user,
        TOKEN_TYPE_MFA,
        MFA_CHALLENGE_MINUTES,
        extra={"pwd": password_fingerprint(user)},
    )


def decode_token(token: str, *, expected_type: str) -> dict:
    """Verify a token and insist it is the kind of token this endpoint accepts.

    The algorithm list is pinned rather than read from the token, and every
    claim the API relies on must be present, so a token cannot arrive without an
    expiry or with a type the caller was never issued.
    """
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError("TOKEN_EXPIRED", "Your session has expired. Please sign in again.", 401) from exc
    except jwt.PyJWTError as exc:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401) from exc
    if payload.get("type") != expected_type:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    return payload


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> User:
    """Resolve the caller from the bearer token, or fail with 401."""
    if credentials is None:
        raise AppError("AUTHENTICATION_REQUIRED", "Sign in to continue.", 401)
    payload = decode_token(credentials.credentials, expected_type=TOKEN_TYPE_ACCESS)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401) from exc
    user = session.get(User, user_id)
    if user is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    # A token is only as good as the session behind it: signing out has to mean
    # something before the access token's own expiry.
    from app.services import session_service

    session_id = payload.get("sid")
    if session_id is None or session_service.live(session, _as_uuid(session_id)) is None:
        raise AppError("SESSION_REVOKED", "That session has ended. Please sign in again.", 401)
    return user


def _as_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (TypeError, ValueError) as exc:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401) from exc


def get_current_session_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> uuid.UUID:
    """The session the caller's access token names, after the same checks."""
    if credentials is None:
        raise AppError("AUTHENTICATION_REQUIRED", "Sign in to continue.", 401)
    payload = decode_token(credentials.credentials, expected_type=TOKEN_TYPE_ACCESS)
    return _as_uuid(payload.get("sid"))


_ADMIN_NEEDS_A_SECOND_FACTOR = (
    "MFA_REQUIRED_FOR_ADMIN",
    "An administrator account signs in with a second factor. Turn one on, or sign "
    "in with the one you have, and try again.",
)


def require_admin(
    user: User = Depends(get_current_user),
    session_id: uuid.UUID = Depends(get_current_session_id),
    session: Session = Depends(get_session),
) -> User:
    """An administrator, on a session that proved a second factor.

    The role alone is not enough and neither is the account's flag: what this
    checks is that the account has a second factor on and that the session making
    the request passed it. A password alone, however privileged the account, opens
    a session that can read and change its own account but nothing an
    administrator can do.
    """
    if user.role != ROLE_ADMIN:
        logger.warning("admin_denied reason=not_an_administrator user_id=%s", user.id)
        raise AppError("FORBIDDEN", "This action needs an administrator account.", 403)
    if user.mfa_enabled_at is None:
        logger.warning("admin_denied reason=no_second_factor_enrolled user_id=%s", user.id)
        raise AppError(*_ADMIN_NEEDS_A_SECOND_FACTOR, 403)
    from app.services import session_service

    record = session_service.live(session, session_id)
    if record is None or record.mfa_verified_at is None:
        logger.warning(
            "admin_denied reason=session_did_not_pass_a_second_factor user_id=%s session_id=%s",
            user.id,
            session_id,
        )
        raise AppError(*_ADMIN_NEEDS_A_SECOND_FACTOR, 403)
    return user
