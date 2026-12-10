"""The backstop: seats come back without anyone reading the event.

The read path reaps, so the case that needs this scheduler is the one nobody
looks at. The test therefore expires a hold and never fetches the event again
until the scheduler has run on its own.
"""

import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.reaper import HoldReaper
from app.core.security import hash_password
from app.models.event import Event
from app.models.hold import Hold
from app.models.user import ROLE_ADMIN, User


def arrange(engine) -> tuple[uuid.UUID, uuid.UUID]:
    """A one-seat event and a live hold on it, written straight to the database."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    admin = User(
        email="reaper-admin@example.com",
        password_hash=hash_password("admin password phrase"),
        role=ROLE_ADMIN,
    )
    buyer = User(email="reaper-buyer@example.com", password_hash=hash_password("correct horse battery"))
    session.add_all([admin, buyer])
    session.flush()
    event = Event(
        event_code="REAP-1",
        name="Reaper Kata",
        venue="Bengaluru",
        category="concert",
        starts_at=datetime.now(timezone.utc) + timedelta(days=4),
        ticket_price=100,
        seats_total=1,
        seats_available=0,
        created_by=admin.id,
    )
    session.add(event)
    session.flush()
    hold = Hold(
        user_id=buyer.id,
        event_id=event.id,
        tickets=1,
        unit_price=100,
        status="held",
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
    )
    session.add(hold)
    session.commit()
    event_id = event.id
    session.close()
    return event_id, buyer.id


def seats(engine, event_id: uuid.UUID) -> int:
    factory = sessionmaker(bind=engine, future=True)
    session = factory()
    try:
        return int(session.scalar(select(Event.seats_available).where(Event.id == event_id)))
    finally:
        session.close()


def test_the_scheduler_returns_a_seat_nobody_asked_about(engine) -> None:
    event_id, _ = arrange(engine)
    assert seats(engine, event_id) == 0

    reaper = HoldReaper(interval_seconds=60, session_factory=sessionmaker(bind=engine, future=True))
    assert reaper.run_once() == 1

    assert seats(engine, event_id) == 1


def test_the_background_thread_ticks_without_a_read(engine) -> None:
    event_id, _ = arrange(engine)
    reaper = HoldReaper(interval_seconds=0.2, session_factory=sessionmaker(bind=engine, future=True))
    reaper.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and seats(engine, event_id) == 0:
            time.sleep(0.1)
    finally:
        reaper.stop()

    assert seats(engine, event_id) == 1


def test_running_it_twice_returns_the_seat_once(engine) -> None:
    """Two reapers overlapping must not invent a seat, because the transition is conditional."""
    event_id, _ = arrange(engine)
    factory = sessionmaker(bind=engine, future=True)
    first, second = (
        HoldReaper(interval_seconds=60, session_factory=factory),
        HoldReaper(interval_seconds=60, session_factory=factory),
    )

    assert first.run_once() == 1
    assert second.run_once() == 0

    assert seats(engine, event_id) == 1
