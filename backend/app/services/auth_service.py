"""Registration and login rules."""

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import dummy_password_hash, hash_password, verify_password
from app.models.user import User
from app.repositories import user_repository

_INVALID_CREDENTIALS = ("INVALID_CREDENTIALS", "Email or password is incorrect.")


def register(session: Session, *, email: str, password: str) -> User:
    """Create a user, rejecting an email that is already taken.

    The duplicate-email error is deliberate: this kata has no verification mail
    channel, so pretending the account was created would leave the user unable
    to sign in with no explanation. The tradeoff and its mitigation are recorded
    in docs/improvements.md.
    """
    if user_repository.get_by_email(session, email) is not None:
        raise AppError("EMAIL_TAKEN", "An account with that email already exists.", 409)
    user = user_repository.create(session, email=email, password_hash=hash_password(password))
    session.commit()
    return user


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
