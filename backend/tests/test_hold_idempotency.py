"""A retried hold must not take the seats twice."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"


def _buyer(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _event(client: TestClient, admin_headers: dict, seats: int = 5) -> str:
    response = client.post(
        "/api/events",
        headers=admin_headers,
        json={
            "event_code": f"IDEM-{uuid.uuid4().hex[:8].upper()}",
            "name": "Retry Night",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=4)).isoformat(),
            "ticket_price": "100.00",
            "seats_total": seats,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _hold(client: TestClient, headers: dict, event_id: str, key: str | None, tickets: int = 1):
    extra = {"Idempotency-Key": key} if key else {}
    return client.post(
        f"/api/events/{event_id}/hold", headers={**headers, **extra}, json={"tickets": tickets}
    )


def _seats_left(client: TestClient, event_id: str) -> int:
    return client.get(f"/api/events/{event_id}").json()["seats_available"]


def test_the_same_key_twice_is_one_hold_and_one_set_of_seats(
    client: TestClient, admin_headers: dict
) -> None:
    headers = _buyer(client)
    event_id = _event(client, admin_headers, seats=5)
    key = str(uuid.uuid4())

    first = _hold(client, headers, event_id, key)
    second = _hold(client, headers, event_id, key)

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]
    assert _seats_left(client, event_id) == 4


def test_a_different_key_is_a_second_hold(client: TestClient, admin_headers: dict) -> None:
    headers = _buyer(client)
    event_id = _event(client, admin_headers, seats=5)

    first = _hold(client, headers, event_id, str(uuid.uuid4()))
    second = _hold(client, headers, event_id, str(uuid.uuid4()))

    assert first.json()["id"] != second.json()["id"]
    assert _seats_left(client, event_id) == 3


def test_no_key_keeps_the_old_behaviour(client: TestClient, admin_headers: dict) -> None:
    """A caller that sends no key is not deduplicated: that is what the key is for."""
    headers = _buyer(client)
    event_id = _event(client, admin_headers, seats=5)

    first = _hold(client, headers, event_id, None)
    second = _hold(client, headers, event_id, None)

    assert first.json()["id"] != second.json()["id"]
    assert _seats_left(client, event_id) == 3


def test_one_key_is_one_hold_per_account_not_per_event(
    client: TestClient, admin_headers: dict
) -> None:
    """Two accounts may use the same key string; the constraint is per account."""
    headers = _buyer(client)
    event_id = _event(client, admin_headers, seats=5)
    key = "shared-key"
    assert _hold(client, headers, event_id, key).status_code == 201

    client.post("/api/auth/register", json={"email": "second@example.com", "password": PASSWORD})
    other = client.post(
        "/api/auth/login", json={"email": "second@example.com", "password": PASSWORD}
    ).json()["access_token"]

    second = _hold(client, {"Authorization": f"Bearer {other}"}, event_id, key)

    assert second.status_code == 201, second.text
    assert _seats_left(client, event_id) == 3
