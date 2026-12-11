"""One hold, one booking, whatever else is happening at the same time.

The auditor found a single-seat hold producing up to four confirmed bookings per
round: confirm() read the hold, decided it was `held`, and created a booking with
no row lock, so every simultaneous caller won. These tests are the ones that
would have failed on that code.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.models.booking import Booking
from app.models.hold import Hold
from tests.second_factor import enrol as _second_factor

ROUNDS = 5
PARALLEL = 20


@pytest.fixture
def racing_client(database_url, monkeypatch):
    """The production wiring: one session per request, so callers really are separate."""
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


def admin_token(client: TestClient) -> str:
    client.post(
        "/api/auth/register",
        json={"email": "holds-admin@example.com", "password": "admin password phrase"},
    )
    token = client.post(
        "/api/auth/login",
        json={"email": "holds-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    from app.core.db import get_session_factory

    session = get_session_factory()()
    session.execute(text("UPDATE users SET role = 'admin' WHERE email = 'holds-admin@example.com'"))
    session.commit()
    session.close()
    # Promoted after signing in, so this session proved no second factor yet. The
    # admin routes read that, so enrol one for this session, as a real admin would.
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return token


def buyer_token(client: TestClient, email: str) -> str:
    client.post("/api/auth/register", json={"email": email, "password": "correct horse battery"})
    return client.post("/api/auth/login", json={"email": email, "password": "correct horse battery"}).json()[
        "access_token"
    ]


def make_single_seat_event(client: TestClient, token: str) -> str:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"RACE-{uuid.uuid4().hex[:8].upper()}",
            "name": "One Seat Race",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
            "ticket_price": "100.00",
            "seats_total": 1,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def count_bookings(event_id: str) -> int:
    from app.core.db import get_session_factory

    session = get_session_factory()()
    try:
        return int(
            session.scalar(
                select(func.count()).select_from(Booking).where(Booking.event_id == uuid.UUID(event_id))
            )
            or 0
        )
    finally:
        session.close()


def test_twenty_simultaneous_confirms_of_one_hold_make_exactly_one_booking(
    racing_client: TestClient,
) -> None:
    admin = admin_token(racing_client)
    buyer = buyer_token(racing_client, "race-confirmer@example.com")
    headers = {"Authorization": f"Bearer {buyer}"}

    for round_number in range(ROUNDS):
        event_id = make_single_seat_event(racing_client, admin)
        hold = racing_client.post(f"/api/events/{event_id}/hold", json={"tickets": 1}, headers=headers)
        assert hold.status_code == 201, hold.text
        hold_id = hold.json()["id"]

        def confirm(target: str = hold_id) -> int:
            return racing_client.post(f"/api/holds/{target}/confirm", headers=headers).status_code

        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            codes = list(pool.map(confirm, [hold_id] * PARALLEL))

        wins = codes.count(201)
        assert wins == 1, (
            f"round {round_number}: {wins} confirmations succeeded out of {PARALLEL}: {sorted(codes)}"
        )
        assert codes.count(409) == PARALLEL - 1, sorted(codes)
        assert count_bookings(event_id) == 1
        assert racing_client.get(f"/api/events/{event_id}").json()["seats_available"] == 0


def test_confirm_and_release_of_one_hold_cannot_both_win(racing_client: TestClient) -> None:
    admin = admin_token(racing_client)
    buyer = buyer_token(racing_client, "race-cancel@example.com")
    headers = {"Authorization": f"Bearer {buyer}"}

    for round_number in range(6):
        event_id = make_single_seat_event(racing_client, admin)
        hold_id = racing_client.post(
            f"/api/events/{event_id}/hold", json={"tickets": 1}, headers=headers
        ).json()["id"]

        def confirm(target: str = hold_id) -> int:
            return racing_client.post(f"/api/holds/{target}/confirm", headers=headers).status_code

        def release(target: str = hold_id) -> int:
            return racing_client.post(f"/api/holds/{target}/release", headers=headers).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            confirmed = pool.submit(confirm, hold_id)
            released = pool.submit(release, hold_id)
            confirm_code, release_code = confirmed.result(), released.result()

        assert (confirm_code == 201) != (release_code == 200), (
            f"round {round_number}: confirm {confirm_code}, release {release_code}"
        )
        bookings = count_bookings(event_id)
        seats = racing_client.get(f"/api/events/{event_id}").json()["seats_available"]
        if confirm_code == 201:
            assert bookings == 1 and seats == 0
        else:
            assert bookings == 0 and seats == 1


def test_an_expired_hold_returns_its_seats_on_a_read_alone(client: TestClient, db_session) -> None:
    """Nobody tries to book, nobody runs the reaper: just look at the storefront."""
    from app.core.security import hash_password
    from app.models.user import ROLE_ADMIN, User

    # The administrator is made through the test session, so this test never needs
    # the process-wide engine the racing tests configure.
    db_session.add(
        User(
            email="read-admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    admin = client.post(
        "/api/auth/login",
        json={"email": "read-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {admin}"})
    buyer = buyer_token(client, "race-reader@example.com")
    headers = {"Authorization": f"Bearer {buyer}"}
    event_id = make_single_seat_event(client, admin)
    hold = client.post(f"/api/events/{event_id}/hold", json={"tickets": 1}, headers=headers).json()

    row = db_session.get(Hold, uuid.UUID(hold["id"]))
    assert row is not None
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()

    assert client.get(f"/api/events/{event_id}").json()["seats_available"] == 1
    listed = client.get("/api/events").json()
    assert [event for event in listed if event["id"] == event_id][0]["seats_available"] == 1
