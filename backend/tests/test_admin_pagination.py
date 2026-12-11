"""The admin booking list answers a page at a time, and says how many there are."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor

PASSWORD = "correct horse battery"


def admin_headers(client: TestClient, db_session: Session) -> dict:
    db_session.add(
        User(
            email="paging-admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "paging-admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    _second_factor(client, headers)
    return headers


def buyer(client: TestClient, n: int) -> dict:
    email = f"paging-buyer-{n}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    token = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def an_event_with(client: TestClient, headers: dict, bookings: int) -> dict:
    event = client.post(
        "/api/events",
        json={
            "event_code": f"PAGE-{uuid.uuid4().hex[:8].upper()}",
            "name": "Paging Night",
            "venue": "Mysuru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
            "ticket_price": "100.00",
            "seats_total": 20,
        },
        headers=headers,
    ).json()
    for n in range(bookings):
        client.post(f"/api/events/{event['id']}/book", json={"tickets": 1}, headers=buyer(client, n))
    return event


def test_the_list_returns_one_page_and_the_total(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = an_event_with(client, admin, 3)

    response = client.get(f"/api/admin/events/{event['id']}/bookings?limit=2", headers=admin)

    assert response.status_code == 200
    assert len(response.json()) == 2
    assert response.headers["x-total-count"] == "3"


def test_the_next_page_holds_the_rest(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    event = an_event_with(client, admin, 3)

    first = client.get(f"/api/admin/events/{event['id']}/bookings?limit=2&offset=0", headers=admin).json()
    second = client.get(f"/api/admin/events/{event['id']}/bookings?limit=2&offset=2", headers=admin).json()

    assert len(first) == 2
    assert len(second) == 1
    assert {row["id"] for row in first}.isdisjoint({row["id"] for row in second})


def test_a_page_size_beyond_the_cap_is_refused(client: TestClient, db_session: Session) -> None:
    """The caller chooses how much it wants, not how much this process builds."""
    admin = admin_headers(client, db_session)
    event = an_event_with(client, admin, 1)

    response = client.get(f"/api/admin/events/{event['id']}/bookings?limit=100000", headers=admin)

    assert response.status_code == 422


def test_an_event_with_no_bookings_answers_an_empty_page_and_a_zero(
    client: TestClient, db_session: Session
) -> None:
    admin = admin_headers(client, db_session)
    event = an_event_with(client, admin, 0)

    response = client.get(f"/api/admin/events/{event['id']}/bookings", headers=admin)

    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["x-total-count"] == "0"
