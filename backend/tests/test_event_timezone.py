"""An event carries its own zone, so every displayed time has one clock."""

from fastapi.testclient import TestClient

from tests.test_events import admin_headers  # noqa: F401 - imported so pytest sees the fixture


def _payload(**overrides) -> dict:
    body = {
        "event_code": "TZ-1",
        "name": "Late Show",
        "venue": "Somewhere",
        "category": "concert",
        "starts_at": "2027-03-01T19:30:00Z",
        "ticket_price": "100.00",
        "seats_total": 10,
    }
    body.update(overrides)
    return body


def test_an_event_without_a_zone_gets_indias(client: TestClient, admin_headers) -> None:
    created = client.post("/api/events", json=_payload(), headers=admin_headers)

    assert created.status_code == 201
    assert created.json()["timezone"] == "Asia/Kolkata"


def test_an_event_can_name_its_own_zone_and_keeps_it(client: TestClient, admin_headers) -> None:
    created = client.post(
        "/api/events", json=_payload(timezone="Europe/London"), headers=admin_headers
    )

    assert created.status_code == 201
    event_id = created.json()["id"]
    fetched = client.get(f"/api/events/{event_id}")
    assert fetched.json()["timezone"] == "Europe/London"


def test_an_unknown_zone_is_refused_by_name(client: TestClient, admin_headers) -> None:
    refused = client.post(
        "/api/events", json=_payload(timezone="Mars/Olympus"), headers=admin_headers
    )

    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "timezone" in error["details"]["fields"]
    assert "Mars/Olympus" in error["details"]["fields"]["timezone"]


def test_the_zone_can_be_changed_on_an_existing_event(client: TestClient, admin_headers) -> None:
    created = client.post("/api/events", json=_payload(), headers=admin_headers)
    event_id = created.json()["id"]

    updated = client.put(
        f"/api/events/{event_id}", json={"timezone": "America/New_York"}, headers=admin_headers
    )

    assert updated.status_code == 200
    assert updated.json()["timezone"] == "America/New_York"
