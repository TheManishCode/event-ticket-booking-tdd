"""The two races that a booking system has to survive."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password
from app.models.event import Event
from app.models.user import User
from app.services import booking_service
from tests.second_factor import enrol as _second_factor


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


def test_two_cancellations_of_the_same_booking_cannot_both_succeed(factories, last_seat_event) -> None:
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


@pytest.fixture
def racing_client(database_url, monkeypatch):
    """An app with the real session dependency: one session per request.

    The shared-session `client` fixture cannot represent two callers at once, so
    the race runs against the production wiring and the test database.
    """
    from app.core import db as db_module
    from app.core.config import get_settings as _settings
    from app.main import create_app as _create_app

    monkeypatch.setenv("DATABASE_URL", database_url)
    _settings.cache_clear()
    monkeypatch.setattr(db_module, "_engine", None)
    monkeypatch.setattr(db_module, "_SessionLocal", None)
    app = _create_app()
    with TestClient(app) as test_client:
        yield test_client
    _settings.cache_clear()


def test_eight_callers_racing_for_the_last_seat_get_exactly_one_booking(racing_client: TestClient) -> None:
    """One seat, eight parallel HTTP bookings: one 201, seven refusals, zero left.

    Read-then-write in application code would let two callers both see a seat and
    both take it. The seat is taken by one conditional UPDATE, so the row decides.
    """
    racing_client.post(
        "/api/auth/register", json={"email": "race-admin@example.com", "password": "admin password phrase"}
    )
    admin_token = racing_client.post(
        "/api/auth/login", json={"email": "race-admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    from sqlalchemy import text as _text

    # Promote the first account to administrator, the same way the seed does.
    from app.core.db import get_session_factory as _factory

    session = _factory()()
    session.execute(_text("UPDATE users SET role = 'admin' WHERE email = 'race-admin@example.com'"))
    session.commit()
    session.close()
    # Promoted after signing in: the admin routes need a session that proved a
    # second factor, so this one enrols one before it is used.
    _second_factor(racing_client, {"Authorization": f"Bearer {admin_token}"})

    racing_client.post(
        "/api/auth/register", json={"email": "race-buyer@example.com", "password": "correct horse battery"}
    )
    buyer_token = racing_client.post(
        "/api/auth/login", json={"email": "race-buyer@example.com", "password": "correct horse battery"}
    ).json()["access_token"]

    event = racing_client.post(
        "/api/events",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "event_code": "RACE-HTTP-1",
            "name": "Last Seat Live",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2030-05-01T18:30:00+00:00",
            "ticket_price": "100.00",
            "seats_total": 1,
        },
    ).json()

    def attempt(_: int) -> tuple[int, str]:
        response = racing_client.post(
            f"/api/events/{event['id']}/book",
            json={"tickets": 1},
            headers={"Authorization": f"Bearer {buyer_token}"},
        )
        body = response.json()
        return response.status_code, (body.get("error") or {}).get("code", "")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))

    statuses = [status for status, _ in results]
    assert statuses.count(201) == 1, results
    assert statuses.count(409) == 7, results
    assert {code for status, code in results if status != 201} == {"INSUFFICIENT_SEATS"}

    final = racing_client.get(f"/api/events/{event['id']}").json()["seats_available"]
    assert final == 0
