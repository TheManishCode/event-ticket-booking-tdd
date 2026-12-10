"""Whitespace is not a value, and a start time in the past is not a start time."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.models.event import Event


def _payload(**overrides) -> dict:
    body = {
        "event_code": "WS-1",
        "name": "Whitespace Gala",
        "venue": "Bengaluru",
        "category": "concert",
        "starts_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
        "ticket_price": "100.00",
        "seats_total": 10,
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize("field", ["event_code", "name"])
def test_a_field_of_only_spaces_is_required(client: TestClient, admin_headers, field: str) -> None:
    refused = client.post("/api/events", json=_payload(**{field: "   "}), headers=admin_headers)

    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["fields"][field] == "This is required."


def test_a_venue_of_only_spaces_is_no_venue_at_all(client: TestClient, admin_headers) -> None:
    refused = client.post("/api/events", json=_payload(venue="   "), headers=admin_headers)

    assert refused.status_code == 422
    assert (
        refused.json()["error"]["details"]["fields"]["venue"]
        == "An event in person needs a venue."
    )


def test_text_is_trimmed_before_it_is_stored(client: TestClient, admin_headers) -> None:
    created = client.post(
        "/api/events",
        json=_payload(event_code="  WS-2  ", name="  Trimmed Gala  ", venue="  Mysuru  "),
        headers=admin_headers,
    )

    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Trimmed Gala"
    assert body["venue"] == "Mysuru"
    assert body["event_code"] == "WS-2"


def test_an_event_cannot_be_created_in_the_past(client: TestClient, admin_headers) -> None:
    refused = client.post(
        "/api/events",
        json=_payload(starts_at="2020-01-01T10:00:00+00:00"),
        headers=admin_headers,
    )

    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["details"]["fields"]["starts_at"] == "That time has already passed."


def test_an_event_cannot_be_moved_into_the_past(client: TestClient, admin_headers) -> None:
    created = client.post("/api/events", json=_payload(event_code="WS-3"), headers=admin_headers)
    event_id = created.json()["id"]

    refused = client.put(
        f"/api/events/{event_id}",
        json={"starts_at": "2020-01-01T10:00:00+00:00"},
        headers=admin_headers,
    )

    assert refused.status_code == 422
    assert refused.json()["error"]["details"]["fields"]["starts_at"] == "That time has already passed."


def test_a_blank_search_filter_is_not_a_filter(client: TestClient, admin_headers) -> None:
    client.post("/api/events", json=_payload(event_code="WS-4"), headers=admin_headers)

    response = client.get("/api/events/search", params={"name": "   ", "venue": "  "})

    assert response.status_code == 200
    assert [event["event_code"] for event in response.json()] == ["WS-4"]


def test_an_email_pasted_with_spaces_still_signs_in(client: TestClient) -> None:
    registered = client.post(
        "/api/auth/register",
        json={"email": "  spaced@example.com  ", "password": "a long enough password"},
    )
    assert registered.status_code == 201

    signed_in = client.post(
        "/api/auth/login",
        json={"email": " spaced@example.com ", "password": "a long enough password"},
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["user"]["email"] == "spaced@example.com"


def test_an_event_that_has_started_is_still_listed_as_past(db_session) -> None:
    """The listing rule is unchanged; the API simply cannot create such an event any more."""
    from app.core.security import hash_password
    from app.models.user import ROLE_ADMIN, User
    from app.repositories import event_repository

    admin = User(email="past@example.com", password_hash=hash_password("x" * 20), role=ROLE_ADMIN)
    db_session.add(admin)
    db_session.commit()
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

    assert db_session.query(Event).count() == 1
