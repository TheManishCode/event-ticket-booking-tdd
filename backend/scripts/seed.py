"""Create the first administrator, a demo buyer and a handful of events.

Run inside the api container or a local venv:
    SEED_ADMIN_EMAIL=... SEED_ADMIN_PASSWORD=... python -m scripts.seed

Two rules, because this script runs on every container boot:

* It does nothing at all unless ENVIRONMENT is development. A deployed app must
  never inherit a demo administrator whose password is written in the repo.
* Even in development the administrator comes from the environment. There is no
  default administrator password anywhere in this tree; without
  SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD the script creates no administrator
  and says so.

The demo buyer is a development fixture for the screenshots and the walkthrough,
and exists only under the same development gate.
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.security import hash_password
from app.models.event import Event
from app.models.user import ROLE_ADMIN, ROLE_USER, User

MINIMUM_PASSWORD_LENGTH = 15


def demo_credentials() -> list[tuple[str, str, str]]:
    """Development-only accounts, for the walkthrough and the screenshots.

    The administrator is deliberately absent: it is created from
    SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD, never from a literal here.

    The addresses use a real top-level domain on purpose: the API validates
    emails, and a reserved name such as `.local` is rejected at sign-in even
    though the seed can write it straight to the database.
    """
    return [
        (
            ROLE_USER,
            os.getenv("SEED_USER_EMAIL", "asha@kata.dev"),
            os.getenv("SEED_USER_PASSWORD", "user-password-123"),
        ),
    ]


def admin_credentials() -> tuple[str, str] | None:
    """The operator's first administrator, or None when they have not set one."""
    email = os.getenv("SEED_ADMIN_EMAIL", "").strip()
    password = os.getenv("SEED_ADMIN_PASSWORD", "")
    if not email or not password:
        return None
    return email, password


def environment_allows_seeding() -> bool:
    """Only a development process may create demo data."""
    return get_settings().environment.lower() == "development"


def _ensure_user(session, email: str, password: str, role: str) -> User:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(password), role=role)
        session.add(user)
        session.flush()
    return user


def main() -> int:
    """Seed development data. Returns 0 whether or not it wrote anything."""
    logger = logging.getLogger("app.seed")
    if not environment_allows_seeding():
        logger.info("seed_skipped reason=environment environment=%s", get_settings().environment)
        print(
            "seed: not run - ENVIRONMENT is "
            f"{get_settings().environment!r}, and demo data is development only."
        )
        return 0

    session = get_session_factory()()

    # The demo buyer needs no secret: it is a development fixture with no
    # privileges, and the documented walkthrough signs in as it. It is created
    # first, so a missing administrator secret cannot take it down with it.
    accounts = demo_credentials()
    for role, email, password in accounts:
        _ensure_user(session, email, password, role)

    operator = admin_credentials()
    if operator is None or len(operator[1]) < MINIMUM_PASSWORD_LENGTH:
        session.commit()
        if operator is None:
            print(
                "seed: demo buyer created; no administrator - set SEED_ADMIN_EMAIL and "
                "SEED_ADMIN_PASSWORD (15 characters or more) to create one. Demo events need "
                "an administrator to own them, so none were created."
            )
        else:
            print(
                f"seed: demo buyer created; no administrator - SEED_ADMIN_PASSWORD must be at "
                f"least {MINIMUM_PASSWORD_LENGTH} characters. Demo events need an administrator "
                "to own them, so none were created."
            )
        return 0

    admin_email, admin_password = operator
    admin = _ensure_user(session, admin_email, admin_password, ROLE_ADMIN)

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
    print(f"seeded admin={admin_email} {summary} events={len(demo_events)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
