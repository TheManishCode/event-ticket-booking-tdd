"""Database access for users."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


def get_by_email(session: Session, email: str) -> User | None:
    normalised = email.strip().lower()
    return session.scalar(select(User).where(User.email == normalised))


def create(session: Session, *, email: str, password_hash: str, role: str = "user") -> User:
    user = User(email=email.strip().lower(), password_hash=password_hash, role=role)
    session.add(user)
    session.flush()
    return user
