"""The one-off retime an operator runs against a database the seed cannot reach."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.security import hash_password
from app.models.event import Event
from app.models.user import ROLE_ADMIN, User
from scripts import retime_demo_events as retime_script

IST = ZoneInfo("Asia/Kolkata")


def _admin(db_session) -> User:
    admin = User(email="ops@kata.dev", password_hash=hash_password("x" * 20), role=ROLE_ADMIN)
    db_session.add(admin)
    db_session.commit()
    return admin


def _event(db_session, admin, code: str, starts_at: datetime, seats: int = 100) -> Event:
    event = Event(
        event_code=code,
        name=f"Event {code}",
        venue="Bengaluru",
        timezone="Asia/Kolkata",
        category="concert",
        starts_at=starts_at,
        ticket_price=100,
        seats_total=seats,
        seats_available=seats,
        created_by=admin.id,
    )
    db_session.add(event)
    db_session.commit()
    return event


def test_it_moves_a_demo_event_to_the_evening_slot(db_session, caplog) -> None:
    admin = _admin(db_session)
    wrong = datetime(2026, 12, 14, 1, 26, tzinfo=timezone.utc)
    _event(db_session, admin, "KATA-MUSIC-01", wrong, seats=240)
    now = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)

    counts = retime_script.retime(db_session, now=now)

    assert counts["retimed"] == 1
    db_session.expire_all()
    moved = db_session.scalar(select(Event).where(Event.event_code == "KATA-MUSIC-01"))
    local = moved.starts_at.astimezone(IST)
    assert (local.hour, local.minute) == (19, 30)
    assert local.date() == datetime(2026, 12, 14).date(), "the slot is three days ahead"
    assert moved.seats_available == 240, "seats are not the command's business"


def test_running_it_twice_changes_nothing_the_second_time(db_session) -> None:
    admin = _admin(db_session)
    now = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
    _event(db_session, admin, "KATA-MUSIC-01", datetime(2026, 12, 14, 1, 26, tzinfo=timezone.utc))

    first = retime_script.retime(db_session, now=now)
    second = retime_script.retime(db_session, now=now)

    assert first["retimed"] == 1
    assert second["retimed"] == 0
    assert second["unchanged"] == 1


def test_a_demo_event_whose_date_has_passed_is_rolled_forward(db_session) -> None:
    admin = _admin(db_session)
    stale = datetime(2020, 1, 1, 20, 0, tzinfo=timezone.utc)
    _event(db_session, admin, "KATA-SPORT-01", stale)
    now = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)

    retime_script.retime(db_session, now=now)

    db_session.expire_all()
    moved = db_session.scalar(select(Event).where(Event.event_code == "KATA-SPORT-01"))
    assert moved.starts_at > now
    local = moved.starts_at.astimezone(IST)
    assert (local.hour, local.minute) == (19, 30)


def test_an_event_that_is_not_a_demo_event_is_never_touched(db_session) -> None:
    admin = _admin(db_session)
    stranger = _event(db_session, admin, "REAL-EVENT-1", datetime(2026, 12, 14, 1, 26, tzinfo=timezone.utc))
    before = stranger.starts_at

    counts = retime_script.retime(db_session, now=datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc))

    db_session.expire_all()
    after = db_session.scalar(select(Event).where(Event.event_code == "REAL-EVENT-1"))
    assert after.starts_at == before
    assert counts["missing"] == 6
