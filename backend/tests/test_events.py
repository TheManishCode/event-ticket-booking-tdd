"""Event administration, listing and search."""

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    admin = User(
        email="admin@example.com", password_hash=hash_password("admin password phrase"), role=ROLE_ADMIN
    )
    db_session.add(admin)
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def user_headers(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def event_payload(**overrides) -> dict:
    payload = {
        "event_code": "KATA-001",
        "name": "Kata Live",
        "venue": "Bengaluru",
        "category": "concert",
        "starts_at": "2030-01-01T18:30:00+00:00",
        "ticket_price": "499.00",
        "seats_total": 100,
    }
    payload.update(overrides)
    return payload


def test_admin_can_create_an_event(client: TestClient, admin_headers: dict) -> None:
    response = client.post("/api/events", json=event_payload(), headers=admin_headers)

    assert response.status_code == 201
    body = response.json()
    assert body["event_code"] == "KATA-001"
    assert body["seats_available"] == 100


def test_creating_an_event_requires_an_admin(client: TestClient, user_headers: dict) -> None:
    response = client.post("/api/events", json=event_payload(), headers=user_headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_creating_an_event_requires_authentication(client: TestClient) -> None:
    response = client.post("/api/events", json=event_payload())

    assert response.status_code == 401


def test_duplicate_event_code_is_rejected(client: TestClient, admin_headers: dict) -> None:
    client.post("/api/events", json=event_payload(), headers=admin_headers)

    response = client.post("/api/events", json=event_payload(name="Second"), headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVENT_CODE_TAKEN"


def test_event_code_is_normalised_before_the_uniqueness_check(
    client: TestClient, admin_headers: dict
) -> None:
    client.post("/api/events", json=event_payload(event_code="kata-001"), headers=admin_headers)

    response = client.post("/api/events", json=event_payload(event_code="  KATA-001 "), headers=admin_headers)

    assert response.status_code == 409


def test_admin_can_update_an_event(client: TestClient, admin_headers: dict) -> None:
    event_id = client.post("/api/events", json=event_payload(), headers=admin_headers).json()["id"]

    response = client.put(
        f"/api/events/{event_id}", json={"name": "Kata Live Reloaded"}, headers=admin_headers
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Kata Live Reloaded"


def test_admin_can_add_seats(client: TestClient, admin_headers: dict) -> None:
    event_id = client.post("/api/events", json=event_payload(), headers=admin_headers).json()["id"]

    response = client.post(f"/api/events/{event_id}/add-seats", json={"seats": 50}, headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["seats_available"] == 150
    assert response.json()["seats_total"] == 150


def test_admin_can_delete_an_event(client: TestClient, admin_headers: dict) -> None:
    event_id = client.post("/api/events", json=event_payload(), headers=admin_headers).json()["id"]

    response = client.delete(f"/api/events/{event_id}", headers=admin_headers)

    assert response.status_code == 204


def test_listing_returns_only_upcoming_events(
    client: TestClient, admin_headers: dict, db_session
) -> None:
    client.post("/api/events", json=event_payload(), headers=admin_headers)
    # An event becomes past by time passing, not by being created in the past,
    # which the API now refuses: seed the row the way it really arises.
    from datetime import datetime, timedelta, timezone

    from app.repositories import event_repository

    admin = db_session.query(User).filter(User.email == "admin@example.com").one()
    event_repository.create(
        db_session,
        event_code="PAST-1",
        name="Past",
        venue="Bengaluru",
        timezone="Asia/Kolkata",
        category="concert",
        starts_at=datetime.now(timezone.utc) - timedelta(days=1),
        ticket_price=100,
        seats_total=10,
        created_by=admin.id,
    )
    db_session.commit()

    response = client.get("/api/events")

    assert response.status_code == 200
    assert [event["event_code"] for event in response.json()] == ["KATA-001"]


def test_search_filters_by_name_venue_category_and_price(client: TestClient, admin_headers: dict) -> None:
    client.post("/api/events", json=event_payload(), headers=admin_headers)
    client.post(
        "/api/events",
        json=event_payload(
            event_code="KATA-002",
            name="Data Night",
            venue="Mysuru",
            category="conference",
            ticket_price="1500.00",
        ),
        headers=admin_headers,
    )

    assert [e["event_code"] for e in client.get("/api/events/search?name=data").json()] == ["KATA-002"]
    assert [e["event_code"] for e in client.get("/api/events/search?venue=mysuru").json()] == ["KATA-002"]
    assert [e["event_code"] for e in client.get("/api/events/search?category=concert").json()] == ["KATA-001"]
    assert [e["event_code"] for e in client.get("/api/events/search?max_price=600").json()] == ["KATA-001"]


def test_search_filters_by_date_range(client: TestClient, admin_headers: dict) -> None:
    client.post("/api/events", json=event_payload(), headers=admin_headers)
    client.post(
        "/api/events",
        json=event_payload(event_code="KATA-003", starts_at="2031-06-01T10:00:00+00:00"),
        headers=admin_headers,
    )

    response = client.get("/api/events/search", params={"date_from": "2031-01-01T00:00:00Z"})

    assert [event["event_code"] for event in response.json()] == ["KATA-003"]


def test_get_one_event_returns_404_when_missing(client: TestClient) -> None:
    response = client.get("/api/events/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "EVENT_NOT_FOUND"
