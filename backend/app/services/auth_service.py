"""Registration and login rules."""

import logging

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import dummy_password_hash, hash_password, verify_password
from app.core.shared_limits import register_address_window
from app.models.user import User
from app.repositories import user_repository
from app.services import mail, mfa_service

_INVALID_CREDENTIALS = ("INVALID_CREDENTIALS", "Email or password is incorrect.")


def register(session: Session, *, email: str, password: str) -> None:
    """Sign up, whether or not the address is already known.

    Returns nothing on purpose. The caller used to be handed the account record and
    put it in the response, which told anyone who asked whether an address had an
    account here, what role it had and whether its second factor was on. The only
    thing the caller may say is that the request was accepted.

    A refusal for an address that exists is an oracle: it tells anyone who asks
    whether a given person has an account here. So this answers a known address
    exactly as it answers a new one, and tells the owner by mail instead, which is
    the only party who should learn that somebody tried. Nothing is overwritten: an
    existing account keeps its password, so the attempt changes nothing for the
    person who owns the address.
    """
    existing = user_repository.get_by_email(session, email)
    if existing is not None:
        # Do the same expensive work a new sign-up does, and throw it away. Without
        # this, the two paths differ by one password hash and a stopwatch tells an
        # attacker which addresses have accounts, which is the whole leak.
        hash_password(password)
        _tell_the_owner_someone_tried(session, existing.email)
        return
    user_repository.create(session, email=email, password_hash=hash_password(password))
    session.commit()


def _tell_the_owner_someone_tried(session: Session, email: str) -> None:
    """Say it to the person who owns the address, and to nobody else.

    Once an hour per address: a spray from many callers would otherwise fill the
    owner's inbox, and the point of the message is that the owner hears, not that
    they hear every time. This budget decides only whether to write; it never
    changes the answer to the request, which is why it lives here and not on the
    route.
    """
    logging.getLogger("app.auth").info("register_existing_address")
    try:
        if register_address_window.hit(session, email):
            return
    except Exception:  # noqa: BLE001 - a notice that cannot be counted still goes out
        pass
    mail.get_mailer().send(
        mail.OutboundMessage(
            to=email,
            subject="Someone tried to sign up with your address",
            body=(
                "Someone tried to create an account with this email address. You already "
                "have one, so nothing has changed and your password is the one you set "
                "before. Sign in as usual. If this was not you, no action is needed: "
                "nothing was created and nobody gained access to your account."
            ),
        )
    )


_WRONG_CURRENT_PASSWORD = (
    "INVALID_CURRENT_PASSWORD",
    "That is not the password this account signs in with.",
)
_FACTOR_OWED = (
    "MFA_CODE_REQUIRED",
    "This account signs in with a second factor, so a code from your authenticator "
    "is needed to change the password.",
)


def change_password(
    session: Session, *, user: User, current_password: str, new_password: str, code: str | None
) -> None:
    """Change the password of a signed-in account, without skipping the factor.

    The old password is required, and so is a code whenever the account has a
    second factor on: a stolen session must not be able to turn itself into a
    permanent one by changing the password it does not know. The caller ends the
    account's other sessions afterwards, which is the half that makes a stolen
    session stop working.
    """
    if not verify_password(current_password, user.password_hash):
        # Same expensive path as a success, so the timing does not say whether the
        # current password was right.
        hash_password(current_password)
        raise AppError(*_WRONG_CURRENT_PASSWORD, 400)
    if user.mfa_enabled_at is not None:
        if not code:
            raise AppError(*_FACTOR_OWED, 400)
        mfa_service.verify_code_for(session, user=user, code=code)
    user.password_hash = hash_password(new_password)
    session.commit()
    logging.getLogger("app.auth").info("password_changed user_id=%s", user.id)


def authenticate(session: Session, *, email: str, password: str) -> User:
    """Return the user when the credentials match, otherwise fail identically.

    An unknown email still runs a real password verification so the two failure
    paths take about the same time.
    """
    user = user_repository.get_by_email(session, email)
    if user is None:
        verify_password(password, dummy_password_hash())
        raise AppError(*_INVALID_CREDENTIALS, 401)
    if not verify_password(password, user.password_hash):
        raise AppError(*_INVALID_CREDENTIALS, 401)
    return user
