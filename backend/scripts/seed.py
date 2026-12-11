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
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.security import hash_password, verify_password
from app.models.event import Event
from app.models.user import ROLE_ADMIN, ROLE_USER, User

MINIMUM_PASSWORD_LENGTH = 15

# The demo venues are in India, and a concert at 1:26 in the morning is the kind
# of detail that makes the whole app look unfinished. The slot is fixed in the
# venues' timezone and stored as UTC, so it does not move with the hour the seed
# happens to run at, nor with the server's own timezone.
DEMO_TIMEZONE = ZoneInfo("Asia/Kolkata")
DEMO_START_HOUR = 19
DEMO_START_MINUTE = 30


def demo_start(now: datetime, days: int) -> datetime:
    """The start time of a demo event that is ``days`` days away."""
    local = now.astimezone(DEMO_TIMEZONE) + timedelta(days=days)
    start = local.replace(
        hour=DEMO_START_HOUR, minute=DEMO_START_MINUTE, second=0, microsecond=0
    )
    return start.astimezone(timezone.utc)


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


CREATED = "created"
KEPT = "kept"
PASSWORD_MISMATCH = "password_mismatch"


def _ensure_user(session, email: str, password: str, role: str) -> tuple[User, str]:
    """Create the account, or keep the one that is there and say which happened.

    Returns the user and what this run did: ``created``, ``kept`` when the stored
    password is the one this run was given, or ``password_mismatch`` when the
    account already exists with a different password.

    A different password is reported, never overwritten. Someone may have changed
    it on purpose, and a seed that silently resets a credential is a worse
    surprise than a loud warning: it would make the account that was working stop
    working instead of the other way round.
    """
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(password), role=role)
        session.add(user)
        session.flush()
        return user, CREATED
    if verify_password(password, user.password_hash):
        return user, KEPT
    return user, PASSWORD_MISMATCH


def _report_mismatch(logger, email: str, role: str, variable: str) -> None:
    """Say out loud that the documented password for an existing account is not the real one.

    This is the failure that looks like a broken login and is not one: the
    password in the README is refused, the account answers "email or password is
    incorrect", and nothing anywhere says the seed left an older password in
    place.
    """
    logger.warning(
        "seed_password_mismatch email=%s role=%s detail=%s",
        email,
        role,
        "the account already exists with a different password, so the documented one will not "
        "sign in; the stored password was left alone",
    )
    print(
        f"seed: {email} already exists with a different password, so the password documented "
        f"for it will not sign in. The stored password was left alone. Delete the account so "
        f"the seed recreates it, or set its password to the documented one ({variable})."
    )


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
    states: list[str] = []
    for role, email, password in accounts:
        _, outcome = _ensure_user(session, email, password, role)
        states.append(f"{email}={outcome}")
        if outcome == PASSWORD_MISMATCH:
            _report_mismatch(logger, email, role, "SEED_USER_PASSWORD")

    operator = admin_credentials()
    if operator is None or len(operator[1]) < MINIMUM_PASSWORD_LENGTH:
        session.commit()
        if operator is None:
            print(
                f"seed: {' '.join(states)}; no administrator - set SEED_ADMIN_EMAIL and "
                "SEED_ADMIN_PASSWORD (15 characters or more) to create one. Demo events need "
                "an administrator to own them, so none were created."
            )
        else:
            print(
                f"seed: {' '.join(states)}; no administrator - SEED_ADMIN_PASSWORD must be at "
                f"least {MINIMUM_PASSWORD_LENGTH} characters. Demo events need an administrator "
                "to own them, so none were created."
            )
        return 0

    admin_email, admin_password = operator
    admin, admin_outcome = _ensure_user(session, admin_email, admin_password, ROLE_ADMIN)
    if admin_outcome == PASSWORD_MISMATCH:
        _report_mismatch(logger, admin_email, ROLE_ADMIN, "SEED_ADMIN_PASSWORD")
    if admin.mfa_enabled_at is None:
        # The admin routes need a session that proved a second factor, so a fresh
        # administrator can sign in and do nothing else. Say it here rather than
        # letting it look like a broken deploy, and enrol nothing on their behalf:
        # the secret belongs to their phone, not to this script.
        print(
            f"seed: administrator {admin.email} has no second factor yet. Sign in, open "
            "Security, and set up an authenticator; the admin routes answer "
            "MFA_REQUIRED_FOR_ADMIN until then."
        )

    now = datetime.now(timezone.utc)
    demo_events = [
        ("KATA-MUSIC-01", "Kata Live: Strings and Synths", "Bengaluru", "concert", 3, "899.00", 240),
        ("KATA-CONF-01", "Craft Conference 2027", "Bengaluru", "conference", 21, "2499.00", 500),
        ("KATA-SPORT-01", "City Derby", "Mysuru", "sports", 9, "599.00", 1200),
        ("KATA-THEATRE-01", "The Night Watch", "Mysuru", "theatre", 14, "349.00", 180),
        ("KATA-MUSIC-02", "Unplugged Rooftop", "Bengaluru", "concert", 30, "1299.00", 90),
        ("KATA-OTHER-01", "Community Meetup", "Hunsur", "other", 5, "0.00", 60),
    ]
    retimed = 0
    for code, name, venue, category, days, price, seats in demo_events:
        starts_at = demo_start(now, days)
        existing = session.scalar(select(Event).where(Event.event_code == code))
        if existing is None:
            session.add(
                Event(
                    event_code=code,
                    name=name,
                    venue=venue,
                    timezone=str(DEMO_TIMEZONE),
                    category=category,
                    starts_at=starts_at,
                    ticket_price=Decimal(price),
                    seats_total=seats,
                    seats_available=seats,
                    created_by=admin.id,
                )
            )
            continue
        # A demo event that already exists keeps its seats, its bookings and its
        # identity, but its start time comes from this fixture: an event placed by
        # an older seed at whatever hour that seed ran is a defect on the first
        # screen, and it stays one until the row itself is corrected.
        if existing.starts_at != starts_at:
            logger.info(
                "seed_event_retimed code=%s was=%s now=%s",
                code,
                existing.starts_at.isoformat(),
                starts_at.isoformat(),
            )
            existing.starts_at = starts_at
            retimed += 1
    session.commit()
    print(
        f"seeded admin={admin_email}={admin_outcome} {' '.join(states)} "
        f"events={len(demo_events)} retimed={retimed}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
