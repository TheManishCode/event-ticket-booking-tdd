"""An event is somewhere or it is online, and it says which."""

from fastapi.testclient import TestClient


def _payload(**overrides) -> dict:
    body = {
        "event_code": "FMT-1",
        "name": "Format Test",
        "venue": "Bengaluru",
        "category": "concert",
        "starts_at": "2027-05-01T14:00:00Z",
        "ticket_price": "100.00",
        "seats_total": 10,
    }
    body.update(overrides)
    return body


def test_an_event_is_in_person_unless_it_says_otherwise(client: TestClient, admin_headers) -> None:
    created = client.post("/api/events", json=_payload(), headers=admin_headers)

    assert created.status_code == 201
    assert created.json()["format"] == "in_person"
    assert created.json()["join_url"] is None


def test_an_online_event_needs_no_venue_and_keeps_its_link(
    client: TestClient, admin_headers
) -> None:
    created = client.post(
        "/api/events",
        json=_payload(format="online", venue="", join_url="https://meet.example.com/kata-live"),
        headers=admin_headers,
    )

    assert created.status_code == 201
    body = created.json()
    assert body["format"] == "online"
    assert body["venue"] == ""
    assert body["join_url"] == "https://meet.example.com/kata-live"


def test_an_event_in_person_without_a_venue_is_refused(client: TestClient, admin_headers) -> None:
    refused = client.post("/api/events", json=_payload(venue=""), headers=admin_headers)

    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["fields"]["venue"] == "An event in person needs a venue."


def test_an_online_event_without_a_link_is_refused(client: TestClient, admin_headers) -> None:
    refused = client.post("/api/events", json=_payload(format="online"), headers=admin_headers)

    assert refused.status_code == 422
    assert (
        refused.json()["error"]["details"]["fields"]["join_url"]
        == "An online event needs a joining link."
    )


def test_a_link_on_an_event_in_person_is_refused_rather_than_ignored(
    client: TestClient, admin_headers
) -> None:
    refused = client.post(
        "/api/events", json=_payload(join_url="https://meet.example.com/x"), headers=admin_headers
    )

    assert refused.status_code == 422
    assert (
        refused.json()["error"]["details"]["fields"]["join_url"]
        == "A joining link is only for an online event."
    )


def test_turning_an_event_online_needs_a_link_to_go_with_it(
    client: TestClient, admin_headers
) -> None:
    created = client.post("/api/events", json=_payload(), headers=admin_headers)
    event_id = created.json()["id"]

    refused = client.put(f"/api/events/{event_id}", json={"format": "online"}, headers=admin_headers)
    assert refused.status_code == 422
    assert "join_url" in refused.json()["error"]["details"]["fields"]

    moved = client.put(
        f"/api/events/{event_id}",
        json={"format": "online", "join_url": "https://meet.example.com/later"},
        headers=admin_headers,
    )
    assert moved.status_code == 200
    assert moved.json()["format"] == "online"
