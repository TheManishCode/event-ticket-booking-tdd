"""Create a known admin, a demo user and a handful of events.

Run inside the api container or a local venv:
    python -m scripts.seed
Credentials come from SEED_ADMIN_EMAIL, SEED_ADMIN_PASSWORD, SEED_USER_EMAIL and
SEED_USER_PASSWORD, with development defaults so `docker compose up` gives a
working demo. Never point this at production.
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.core.db import get_session_factory
from app.core.security import hash_password
from app.models.event import Event
from app.models.user import ROLE_ADMIN, ROLE_USER, User


def demo_credentials() -> list[tuple[str, str, str]]:
    """The accounts the README documents, so a test can prove they work through the API.

    The addresses use a real top-level domain on purpose: the API validates
    emails, and a reserved name such as `.local` is rejected at sign-in even
    though the seed can write it straight to the database.
    """
    return [
        (
            ROLE_ADMIN,
            os.getenv("SEED_ADMIN_EMAIL", "admin@kata.dev"),
            os.getenv("SEED_ADMIN_PASSWORD", "admin-password-123"),
        ),
        (
            ROLE_USER,
            os.getenv("SEED_USER_EMAIL", "asha@kata.dev"),
            os.getenv("SEED_USER_PASSWORD", "user-password-123"),
        ),
    ]


def _ensure_user(session, email: str, password: str, role: str) -> User:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(password), role=role)
        session.add(user)
        session.flush()
    return user


def main() -> None:
    session = get_session_factory()()
    admin: User | None = None
    accounts = demo_credentials()
    for role, email, password in accounts:
        created = _ensure_user(session, email, password, role)
        if role == ROLE_ADMIN:
            admin = created
    if admin is None:  # pragma: no cover - demo_credentials always includes an admin
        raise RuntimeError("the demo credentials list needs an administrator")

    now = datetime.now(timezone.utc)
    demo_events = [
        ("KATA-MUSIC-01", "Kata Live: Strings and Synths", "Bengaluru", "concert", 3, "899.00", 240),
        ("KATA-CONF-01", "Craft Conference 2027", "Bengaluru", "conference", 21, "2499.00", 500),
        ("KATA-SPORT-01", "City Derby", "Mysuru", "sports", 9, "599.00", 1200),
        ("KATA-THEATRE-01", "The Night Watch", "Mysuru", "theatre", 14, "349.00", 180),
        ("KATA-MUSIC-02", "Unplugged Rooftop", "Bengaluru", "concert", 30, "1299.00", 90),
        ("KATA-OTHER-01", "Community Meetup", "Hunsur", "other", 5, "0.00", 60),
    ]
    for code, name, venue, category, days, price, seats in demo_events:
        if session.scalar(select(Event).where(Event.event_code == code)) is None:
            session.add(
                Event(
                    event_code=code,
                    name=name,
                    venue=venue,
                    category=category,
                    starts_at=now + timedelta(days=days),
                    ticket_price=Decimal(price),
                    seats_total=seats,
                    seats_available=seats,
                    created_by=admin.id,
                )
            )
    session.commit()
    summary = ", ".join(f"{role}={email}" for role, email, _ in accounts)
    print(f"seeded {summary} events={len(demo_events)}")


if __name__ == "__main__":
    main()
