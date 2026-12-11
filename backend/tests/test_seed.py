"""The demo accounts the README promises must actually work through the API.

The seed runs on every container boot and never re-sets the password of an
account that already exists, so an account created before a password change
keeps the old one and the documented password silently stops working. These
tests pin what the seed says when that has happened: the account is reported,
never quietly overwritten, because someone may have changed that password on
purpose.
"""

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models.event import Event
from app.models.user import ROLE_ADMIN, ROLE_USER, User
from scripts import seed


@pytest.fixture
def seed_into(db_session, engine, monkeypatch):
    """Point the seed at the test database, as development, instead of the configured one."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(seed, "get_session_factory", lambda: factory)
    monkeypatch.setenv("ENVIRONMENT", "development")
    get_settings.cache_clear()
    yield db_session
    get_settings.cache_clear()


def buyer() -> tuple[str, str]:
    role_email_password = seed.demo_credentials()[0]
    return role_email_password[1], role_email_password[2]


def test_every_seeded_demo_account_can_register_and_sign_in(client: TestClient) -> None:
    for role, email, password in seed.demo_credentials():
        registered = client.post("/api/auth/register", json={"email": email, "password": password})
        assert registered.status_code == 201, f"{role} account {email} was rejected on registration"

        signed_in = client.post("/api/auth/login", json={"email": email, "password": password})
        assert signed_in.status_code == 200, f"{role} account {email} could not sign in"
        assert signed_in.json()["user"]["email"] == email


def test_a_fresh_seed_says_which_accounts_it_created(seed_into, capsys) -> None:
    email, _ = buyer()

    assert seed.main() == 0

    assert f"{email}=created" in capsys.readouterr().out


def test_a_second_seed_run_says_it_kept_the_account_rather_than_creating_it(
    seed_into, capsys
) -> None:
    email, _ = buyer()
    assert seed.main() == 0
    capsys.readouterr()

    assert seed.main() == 0

    out = capsys.readouterr().out
    assert f"{email}=kept" in out
    assert f"{email}=created" not in out


def test_an_existing_buyer_with_a_different_password_is_reported_and_left_alone(
    seed_into, caplog, capsys
) -> None:
    email, documented = buyer()
    seed_into.add(
        User(email=email, password_hash=hash_password("an-older-password"), role=ROLE_USER)
    )
    seed_into.commit()

    with caplog.at_level(logging.WARNING, logger="app.seed"):
        assert seed.main() == 0

    line = next(
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("seed_password_mismatch")
    )
    assert email in line
    seed_into.expire_all()
    stored = seed_into.scalar(select(User).where(User.email == email))
    assert verify_password("an-older-password", stored.password_hash), "the seed reset a password"
    assert not verify_password(documented, stored.password_hash)

    out = capsys.readouterr().out
    assert f"{email}=password_mismatch" in out
    assert "will not sign in" in out


def test_an_existing_administrator_with_a_different_password_is_reported(
    seed_into, monkeypatch, caplog
) -> None:
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "the-documented-operator-password")
    seed_into.add(
        User(
            email="ops@example.com",
            password_hash=hash_password("a-different-operator-password"),
            role=ROLE_ADMIN,
        )
    )
    seed_into.commit()

    with caplog.at_level(logging.WARNING, logger="app.seed"):
        assert seed.main() == 0

    line = next(
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("seed_password_mismatch")
    )
    assert "ops@example.com" in line
    assert "role=admin" in line


def test_a_matching_password_produces_no_mismatch_warning(seed_into, caplog) -> None:
    email, documented = buyer()
    seed_into.add(User(email=email, password_hash=hash_password(documented), role=ROLE_USER))
    seed_into.commit()

    with caplog.at_level(logging.WARNING, logger="app.seed"):
        assert seed.main() == 0

    assert not [
        r for r in caplog.records if r.getMessage().startswith("seed_password_mismatch")
    ]


def test_seeded_events_start_at_an_evening_hour_in_the_venues_timezone(
    seed_into, monkeypatch
) -> None:
    """A demo concert at 1:26 in the morning is what deriving the start from "now" cost."""
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "the-documented-operator-password")

    assert seed.main() == 0

    seed_into.expire_all()
    events = seed_into.scalars(select(Event)).all()
    assert events
    for event in events:
        local = event.starts_at.astimezone(ZoneInfo("Asia/Kolkata"))
        assert (local.hour, local.minute) == (19, 30), f"{event.event_code} starts at {local}"
        assert event.starts_at > datetime.now(timezone.utc), f"{event.event_code} is in the past"


def test_an_existing_demo_event_placed_at_the_wrong_hour_is_retimed(seed_into, monkeypatch, caplog):
    """An event an older seed placed at 1:26 am stays wrong until the row is fixed."""
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "the-documented-operator-password")
    assert seed.main() == 0
    seed_into.expire_all()
    event = seed_into.scalar(select(Event).where(Event.event_code == "KATA-MUSIC-01"))
    booked = event.seats_available
    event.starts_at = datetime(2026, 12, 14, 1, 26, tzinfo=timezone.utc)
    seed_into.commit()

    with caplog.at_level(logging.INFO, logger="app.seed"):
        assert seed.main() == 0

    seed_into.expire_all()
    corrected = seed_into.scalar(select(Event).where(Event.event_code == "KATA-MUSIC-01"))
    local = corrected.starts_at.astimezone(ZoneInfo("Asia/Kolkata"))
    assert (local.hour, local.minute) == (19, 30)
    assert corrected.seats_available == booked, "retiming changed the seat count"
    line = next(
        r.getMessage() for r in caplog.records if r.getMessage().startswith("seed_event_retimed")
    )
    assert "KATA-MUSIC-01" in line


def test_a_fresh_administrator_is_told_to_enrol_a_second_factor(
    seed_into, capsys, monkeypatch
) -> None:
    """The admin routes refuse a session that proved no second factor, so say so.

    A deploy log that says nothing leaves the operator with a password that signs
    in and an account that can do nothing, which reads as a broken deploy.
    """
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "first-admin@kata.dev")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "admin password phrase")

    assert seed.main() == 0

    out = capsys.readouterr().out
    assert "first-admin@kata.dev has no second factor yet" in out
    assert "MFA_REQUIRED_FOR_ADMIN" in out
