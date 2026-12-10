"""Registration and login rules."""

import logging

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import dummy_password_hash, hash_password, verify_password
from app.models.user import User
from app.repositories import user_repository
from app.services import mail

_INVALID_CREDENTIALS = ("INVALID_CREDENTIALS", "Email or password is incorrect.")


def register(session: Session, *, email: str, password: str) -> User:
    """Sign up, whether or not the address is already known.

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
        _tell_the_owner_someone_tried(existing.email)
        return existing
    user = user_repository.create(session, email=email, password_hash=hash_password(password))
    session.commit()
    return user


def _tell_the_owner_someone_tried(email: str) -> None:
    """Say it to the person who owns the address, and to nobody else."""
    logging.getLogger("app.auth").info("register_existing_address")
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
