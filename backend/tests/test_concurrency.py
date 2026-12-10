"""The two races that a booking system has to survive."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password
from app.models.event import Event
from app.models.user import User
from app.services import booking_service


@pytest.fixture
def factories(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture
def last_seat_event(factories) -> dict:
    session = factories()
    user = User(email="racer@example.com", password_hash=hash_password("correct horse battery"))
    session.add(user)
    session.flush()
    event = Event(
        event_code="RACE-1",
        name="Last Seat",
        venue="Bengaluru",
        category="concert",
        starts_at=datetime.now(timezone.utc) + timedelta(days=10),
        ticket_price=Decimal("100.00"),
        seats_total=1,
        seats_available=1,
        created_by=user.id,
    )
    session.add(event)
    session.commit()
    event_id, user_id = event.id, user.id
    session.close()
    return {"event_id": event_id, "user_id": user_id}


def test_two_bookings_for_the_last_seat_cannot_both_succeed(factories, last_seat_event) -> None:
    def attempt() -> str:
        session = factories()
        try:
            booking_service.book(
                session,
                user_id=last_seat_event["user_id"],
                event_id=last_seat_event["event_id"],
                tickets=1,
            )
            return "booked"
        except Exception as exc:  # noqa: BLE001 - the failure code is the assertion
            return getattr(exc, "code", "error")
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: attempt(), range(2)))

    assert sorted(outcomes) == ["INSUFFICIENT_SEATS", "booked"]
    session = factories()
    assert session.get(Event, last_seat_event["event_id"]).seats_available == 0
    session.close()


def test_two_cancellations_of_the_same_booking_cannot_both_succeed(
    factories, last_seat_event
) -> None:
    session = factories()
    booking = booking_service.book(
        session,
        user_id=last_seat_event["user_id"],
        event_id=last_seat_event["event_id"],
        tickets=1,
    )
    booking_id = booking.id
    session.close()

    def attempt() -> str:
        session = factories()
        try:
            booking_service.cancel(session, user_id=last_seat_event["user_id"], booking_id=booking_id)
            return "cancelled"
        except Exception as exc:  # noqa: BLE001
            return getattr(exc, "code", "error")
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: attempt(), range(2)))

    assert sorted(outcomes) == ["ALREADY_CANCELLED", "cancelled"]
    session = factories()
    assert session.get(Event, last_seat_event["event_id"]).seats_available == 1
    session.close()
