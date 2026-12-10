"""Registration and login rules."""

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import hash_password, verify_password
from app.models.user import User
from app.repositories import user_repository


def register(session: Session, *, email: str, password: str) -> User:
    """Create a user, rejecting an email that is already taken."""
    if user_repository.get_by_email(session, email) is not None:
        raise AppError("EMAIL_TAKEN", "An account with that email already exists.", 409)
    user = user_repository.create(session, email=email, password_hash=hash_password(password))
    session.commit()
    return user


def authenticate(session: Session, *, email: str, password: str) -> User:
    """Return the user when the credentials match, otherwise fail with 401."""
    user = user_repository.get_by_email(session, email)
    if user is None or not verify_password(password, user.password_hash):
        raise AppError("INVALID_CREDENTIALS", "Email or password is incorrect.", 401)
    return user
