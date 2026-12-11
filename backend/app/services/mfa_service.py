"""Two-step sign-in: an authenticator app, and codes for when the phone is gone.

Two things are true at once here. A second factor is only worth having if a
stolen password alone is not enough, so a correct password on an enrolled
account buys a five-minute receipt rather than a session. And a second factor is
only worth having if losing the phone is survivable, so enrolment hands out ten
one-time recovery codes, hashed, spendable exactly once.

Nothing in this module reveals whether an account exists: it is only ever reached
after a password has been verified, or by a signed-in user about their own
account.
"""

import hashlib
import logging
import secrets
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import totp
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import account_backoff
from app.core.security import (
    TOKEN_TYPE_MFA,
    decode_token,
    password_fingerprint,
    verify_password,
)
from app.core.shared_limits import mfa_receipt_failures
from app.models.recovery_code import RecoveryCode
from app.models.user import User

RECOVERY_CODE_COUNT = 10

# No I, O, 0 or 1: a recovery code gets read off a screen and typed by a person
# who has just lost their phone, and those four are the pairs people mix up.
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_ALREADY_ON = (
    "MFA_ALREADY_ON",
    "Two-step sign-in is already on for this account. Turn it off first.",
    409,
)
_NOT_ON = ("MFA_NOT_ON", "Two-step sign-in is not on for this account.", 409)
_NOT_STARTED = (
    "MFA_NOT_STARTED",
    "Start setting up two-step sign-in before confirming it.",
    409,
)
_BAD_PASSWORD = (
    "INVALID_CREDENTIALS",
    "That password is not right.",
    401,
)
_BAD_CODE = (
    "MFA_CODE_INVALID",
    "That code is not right. Check the code in your app and try again.",
    401,
)
_BAD_CHALLENGE = (
    "MFA_CHALLENGE_INVALID",
    "That sign-in has expired. Enter your password again.",
    401,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pause(seconds: float) -> None:
    """Make a guessing caller wait. Tests replace this with a recorder."""
    time.sleep(seconds)


def _refuse_after_failure(key: str) -> None:
    """Count one wrong code, and slow the next attempt if there have been several."""
    delay = account_backoff.record_failure(key)
    if delay:
        _pause(delay)
    raise AppError(*_BAD_CODE)


def _hash_code(code: str) -> str:
    normalised = code.strip().replace("-", "").replace(" ", "").upper()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _new_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def begin_setup(session: Session, *, user: User) -> tuple[str, str]:
    """Start an enrolment: a fresh secret, and the link an app can scan.

    The secret is stored straight away but does nothing until a code proves the
    app holds it. A half-finished enrolment must not be able to lock anyone out,
    so nothing reads this secret while mfa_enabled_at is empty.
    """
    if user.mfa_enabled_at is not None:
        raise AppError(*_ALREADY_ON)
    secret = totp.generate_secret()
    user.totp_secret = secret
    user.totp_last_counter = None
    session.commit()
    uri = totp.provisioning_uri(
        secret, account=user.email, issuer=get_settings().mfa_issuer
    )
    logging.getLogger("app.auth").info("mfa_setup_started user_id=%s", user.id)
    return secret, uri


def confirm_setup(session: Session, *, user: User, code: str) -> list[str]:
    """Turn two-step on once a code from the app proves the secret arrived.

    This is the only moment the recovery codes are readable. They are returned
    once, stored as digests, and never shown again; losing them means asking an
    administrator, which is the point of them being worth keeping.
    """
    if user.mfa_enabled_at is not None:
        raise AppError(*_ALREADY_ON)
    if not user.totp_secret:
        raise AppError(*_NOT_STARTED)
    counter = totp.matching_counter(user.totp_secret, code)
    if counter is None:
        _refuse_after_failure(f"mfa:user:{user.id}")
    user.mfa_enabled_at = _now()
    user.totp_last_counter = counter
    codes = _replace_recovery_codes(session, user=user)
    session.commit()
    logging.getLogger("app.auth").info(
        "mfa_enabled user_id=%s recovery_codes=%s", user.id, len(codes)
    )
    return codes


def disable(session: Session, *, user: User, password: str) -> None:
    """Turn two-step off, and throw the recovery codes away with the secret.

    The password is required even though the caller is signed in: turning a
    second factor off is exactly what someone holding a borrowed session would
    want to do first.
    """
    if user.mfa_enabled_at is None:
        raise AppError(*_NOT_ON)
    if not verify_password(password, user.password_hash):
        # The person typed a password, so the refusal has to be about the
        # password. Answering "that code is not right" here sends them looking
        # for the wrong thing.
        delay = account_backoff.record_failure(f"mfa:user:{user.id}")
        if delay:
            _pause(delay)
        raise AppError(*_BAD_PASSWORD)
    user.totp_secret = None
    user.mfa_enabled_at = None
    user.totp_last_counter = None
    for row in _codes_of(session, user=user):
        session.delete(row)
    session.commit()
    logging.getLogger("app.auth").info("mfa_disabled user_id=%s", user.id)


def regenerate_recovery_codes(session: Session, *, user: User, code: str) -> list[str]:
    """Replace the recovery codes, spending one code to do it."""
    if user.mfa_enabled_at is None or not user.totp_secret:
        raise AppError(*_NOT_ON)
    counter = totp.matching_counter(user.totp_secret, code)
    if counter is None or _is_replay(user, counter):
        _refuse_after_failure(f"mfa:user:{user.id}")
    user.totp_last_counter = counter
    codes = _replace_recovery_codes(session, user=user)
    session.commit()
    logging.getLogger("app.auth").info("mfa_recovery_codes_rotated user_id=%s", user.id)
    return codes


def verify_challenge(session: Session, *, token: str, code: str) -> User:
    """Spend a challenge: a code from the app, or one of the recovery codes."""
    claims = decode_token(token, expected_type=TOKEN_TYPE_MFA)
    user = session.get(User, _subject(claims))
    if user is None or user.mfa_enabled_at is None or not user.totp_secret:
        raise AppError(*_BAD_CHALLENGE)
    if _password_changed_since_issue(user, claims):
        # The password changed after this receipt was issued, which is the moment
        # every session on the account was meant to end.
        raise AppError(*_BAD_CHALLENGE)

    # One receipt is one five-minute window to type a code. Ten wrong codes end
    # it, counted on the receipt itself rather than the account, so the receipt
    # that signing in again buys is a fresh key and still works. The delay alone
    # is not enough: it costs a few seconds a guess and never refuses one.
    if mfa_receipt_failures.retry_after(session, token):
        raise AppError(*_BAD_CHALLENGE)

    key = f"mfa:user:{user.id}"
    counter = totp.matching_counter(user.totp_secret, code)
    if counter is not None:
        if _is_replay(user, counter):
            mfa_receipt_failures.record(session, token)
            _refuse_after_failure(key)
        user.totp_last_counter = counter
        session.commit()
    elif not _spend_recovery_code(session, user=user, code=code):
        mfa_receipt_failures.record(session, token)
        _refuse_after_failure(key)
    mfa_receipt_failures.clear(session, token)
    account_backoff.clear(key)
    logging.getLogger("app.auth").info("mfa_challenge_passed user_id=%s", user.id)
    return user


def verify_code_for(session: Session, *, user: User, code: str) -> None:
    """Prove a code for a signed-in account, for a step that must not skip the factor.

    Changing a password with the old password alone would let a stolen session turn
    itself into a permanent one, so the code is required wherever the account has a
    factor on. Same replay rule as the challenge endpoint: a code that has already
    been used is not a code.
    """
    if user.mfa_enabled_at is None or not user.totp_secret:
        raise AppError(*_BAD_CHALLENGE)
    key = f"mfa:user:{user.id}"
    counter = totp.matching_counter(user.totp_secret, code)
    if counter is not None:
        if _is_replay(user, counter):
            _refuse_after_failure(key)
            raise AppError(*_BAD_CHALLENGE)
        user.totp_last_counter = counter
        session.commit()
    elif not _spend_recovery_code(session, user=user, code=code):
        _refuse_after_failure(key)
        raise AppError(*_BAD_CHALLENGE)
    account_backoff.clear(key)


def remaining_recovery_codes(session: Session, *, user: User) -> int:
    """How many codes are left, so a page can say the set is running out."""
    return sum(1 for row in _codes_of(session, user=user) if row.used_at is None)


def _is_replay(user: User, counter: int) -> bool:
    return user.totp_last_counter is not None and counter <= user.totp_last_counter


def _password_changed_since_issue(user: User, claims: dict) -> bool:
    """Was the password changed after this receipt was issued?"""
    issued_for = claims.get("pwd")
    if not isinstance(issued_for, str):
        return True
    return issued_for != password_fingerprint(user)


def subject_of(token: str) -> uuid.UUID | None:
    """The account a challenge token names, without spending or trusting it.

    Used to count a failed code against the right account. It decodes with the
    signature checked, so a token this app did not issue names nobody.
    """
    try:
        return _subject(decode_token(token, expected_type=TOKEN_TYPE_MFA))
    except Exception:  # noqa: BLE001 - an unreadable token counts toward nothing
        return None


def _subject(claims: dict) -> uuid.UUID:
    try:
        return uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise AppError(*_BAD_CHALLENGE) from exc


def _codes_of(session: Session, *, user: User) -> list[RecoveryCode]:
    return list(
        session.scalars(select(RecoveryCode).where(RecoveryCode.user_id == user.id)).all()
    )


def _replace_recovery_codes(session: Session, *, user: User) -> list[str]:
    """Fresh codes, and the old set stops working in the same transaction."""
    for row in _codes_of(session, user=user):
        session.delete(row)
    session.flush()
    codes = [_new_code() for _ in range(RECOVERY_CODE_COUNT)]
    for code in codes:
        session.add(RecoveryCode(user_id=user.id, code_hash=_hash_code(code)))
    session.flush()
    return codes


def _spend_recovery_code(session: Session, *, user: User, code: str) -> bool:
    """Use one up. A second use of the same code is not a recovery."""
    row = session.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user.id,
            RecoveryCode.code_hash == _hash_code(code),
        )
    )
    if row is None or row.used_at is not None:
        return False
    row.used_at = _now()
    session.commit()
    logging.getLogger("app.auth").info(
        "mfa_recovery_code_used user_id=%s remaining=%s",
        user.id,
        remaining_recovery_codes(session, user=user),
    )
    return True
