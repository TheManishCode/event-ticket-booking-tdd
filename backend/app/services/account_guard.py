"""The ceiling on consecutive failed sign-ins, and the way back from it.

NIST SP 800-63B caps consecutive failed authentication attempts on one account at
100. What it forbids is the other half: a silent lockout. So reaching the ceiling
does not quietly fall back to a password-only sign-in, which would hand anyone who
guessed the password the account minus its second factor, and it does not answer
"wrong password" for ever, which is what a lockout looks like to the person who
owns the account. It disables the authenticator, mails the owner, and leaves one
road back: a password reset, which proves the mailbox, after which the person
enrols a new authenticator.
"""

import logging

from sqlalchemy.orm import Session

from app.core.shared_limits import login_consecutive_failures
from app.models.user import User
from app.services import mail

# The ceiling, named once. The counter is per account, so attempts spread across
# many callers still add up to the same number.
CEILING = 100

_LOCKED_SUBJECT = "Sign-in attempts on your account reached the limit"
_LOCKED_BODY = (
    "Too many sign-in attempts failed on this account in a row, so its second factor "
    "has been switched off until you say otherwise.\n\n"
    "Your password still works, but signing in now answers that the account needs a "
    "reset rather than letting you in. That is deliberate: it means nobody can strip "
    "the second factor off your account by guessing at it.\n\n"
    "Use the password reset link on the sign-in page. That proves you can read this "
    "mailbox, and once you have set a new password you can set up your authenticator "
    "again. If this was not you, reset the password anyway: the attempts failed, so "
    "nobody got in."
)


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def note_failure(session: Session, *, user_id) -> int:
    """Count one failed sign-in and lock the authenticator at the ceiling."""
    if user_id is None:
        return 0
    count = login_consecutive_failures.record(session, str(user_id))
    if count < CEILING:
        return count
    user = session.get(User, user_id)
    if user is None or user.mfa_locked_at is not None:
        return count
    user.mfa_locked_at = _now()
    session.commit()
    logging.getLogger("app.auth").warning(
        "sign_in_ceiling_reached user_id=%s consecutive_failures=%s", user.id, count
    )
    mail.get_mailer().send(
        mail.OutboundMessage(to=user.email, subject=_LOCKED_SUBJECT, body=_LOCKED_BODY)
    )
    return count


def note_success(session: Session, *, user_id) -> None:
    """A completed sign-in clears the run of failures."""
    if user_id is not None:
        login_consecutive_failures.clear(session, str(user_id))


def locked(user: User) -> bool:
    return user.mfa_locked_at is not None


def unlock(session: Session, *, user: User) -> None:
    """Open the account again, after the mailbox has been proved."""
    if user.mfa_locked_at is not None:
        user.mfa_locked_at = None
        user.totp_secret = None
        session.commit()
        logging.getLogger("app.auth").info("account_unlocked user_id=%s", user.id)
