"""Single-use admission links: encrypted, bound to one booking, used once.

The link is the thing an attendee shows at the door, so it has to survive being
copied, pasted into a chat and forwarded. Encryption keeps the booking details
out of the URL, and the single-use row is what stops a forwarded link being
admitted twice.
"""

import base64
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User
from app.services import ticket_link_service
from tests.second_factor import enrol as _second_factor


def _key(seed: int) -> str:
    return base64.urlsafe_b64encode(bytes([seed]) * 32).decode().rstrip("=")


@pytest.fixture
def link_keys(monkeypatch) -> str:
    monkeypatch.setenv("TICKET_LINK_KEY", _key(7))
    monkeypatch.delenv("TICKET_LINK_KEY_PREVIOUS", raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield _key(7)
    get_settings.cache_clear()


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    db_session.add(
        User(
            email="admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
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


@pytest.fixture
def other_user_headers(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "ravi@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "ravi@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def booking(client: TestClient, admin_headers: dict, user_headers: dict) -> dict:
    event = client.post(
        "/api/events",
        headers=admin_headers,
        json={
            "event_code": "KATA-LINK-1",
            "name": "Link Night",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": "2030-01-01T18:30:00+00:00",
            "ticket_price": "499.00",
            "seats_total": 10,
        },
    ).json()
    return client.post(f"/api/events/{event['id']}/book", headers=user_headers, json={"tickets": 2}).json()


def test_reading_the_pass_does_not_spend_it(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    """A chat app unfurls a pasted link with a GET. That must not burn the ticket."""
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]

    for _ in range(3):
        shown = client.get(f"/api/tickets/{token}")
        assert shown.status_code == 200
        assert shown.json()["admitted"] is False

    admitted = client.post(f"/api/tickets/{token}/admit")
    assert admitted.status_code == 200
    assert admitted.json()["admitted"] is True

    after = client.get(f"/api/tickets/{token}")
    assert after.json()["admitted"] is True


def test_an_owner_can_issue_a_link_and_it_resolves_to_the_booking(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    issued = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers)

    assert issued.status_code == 201
    token = issued.json()["token"]
    resolved = client.get(f"/api/tickets/{token}")

    assert resolved.status_code == 200
    assert resolved.json()["booking_id"] == booking["id"]
    assert resolved.json()["event_name"] == "Link Night"
    assert resolved.json()["tickets"] == 2


def test_the_link_does_not_carry_the_booking_in_plain_text(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]

    assert booking["id"] not in token
    assert "KATA-LINK-1" not in token
    assert "Link" not in token


def test_a_tampered_token_is_rejected(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]
    parts = token.split(".")
    ciphertext = list(parts[3])
    ciphertext[-1] = "A" if ciphertext[-1] != "A" else "B"
    parts[3] = "".join(ciphertext)

    response = client.get(f"/api/tickets/{'.'.join(parts)}")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ticket_link_invalid"


def test_a_token_signed_with_another_key_is_rejected(
    client: TestClient, user_headers: dict, booking: dict, link_keys, monkeypatch
) -> None:
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]
    monkeypatch.setenv("TICKET_LINK_KEY", _key(9))
    from app.core.config import get_settings

    get_settings.cache_clear()

    response = client.get(f"/api/tickets/{token}")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ticket_link_invalid"


def test_an_expired_link_is_rejected(client: TestClient, booking: dict, link_keys, db_session) -> None:
    token = ticket_link_service.issue(db_session, booking_id=booking["id"], ttl_minutes=-1).token

    response = client.get(f"/api/tickets/{token}")

    assert response.status_code == 410
    assert response.json()["error"]["code"] == "ticket_link_expired"


def test_a_link_can_only_be_used_once(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]

    assert client.post(f"/api/tickets/{token}/admit").status_code == 200
    second = client.post(f"/api/tickets/{token}/admit")

    assert second.status_code == 410
    assert second.json()["error"]["code"] == "ticket_link_used"


def test_another_user_cannot_issue_a_link_for_someone_elses_booking(
    client: TestClient, other_user_headers: dict, booking: dict, link_keys
) -> None:
    response = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=other_user_headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "booking_not_found"


def test_a_link_for_a_cancelled_booking_is_rejected(
    client: TestClient, user_headers: dict, booking: dict, link_keys
) -> None:
    client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers)

    response = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "booking_cancelled"


def test_a_link_issued_under_the_previous_key_still_resolves(
    client: TestClient, user_headers: dict, booking: dict, link_keys, monkeypatch
) -> None:
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]

    # Rotate: a new key signs from now on, the old key stays trusted until its links expire.
    monkeypatch.setenv("TICKET_LINK_KEY", _key(11))
    monkeypatch.setenv("TICKET_LINK_KEY_PREVIOUS", link_keys)
    from app.core.config import get_settings

    get_settings.cache_clear()

    assert client.get(f"/api/tickets/{token}").status_code == 200


def test_two_simultaneous_uses_admit_exactly_one(
    client: TestClient, user_headers: dict, booking: dict, link_keys, db_session
) -> None:
    token = ticket_link_service.issue(db_session, booking_id=booking["id"], ttl_minutes=60).token
    results: list[bool] = []
    lock = threading.Lock()
    factory = sessionmaker(bind=db_session.get_bind(), future=True)

    def consume() -> None:
        # A session is not thread-safe, so each thread gets its own; the single
        # use rule has to hold at the database, not in the process.
        try:
            with factory() as thread_session:
                ticket_link_service.consume(thread_session, token)
        except AppError as error:
            assert error.code == "ticket_link_used"
            admitted = False
        else:
            admitted = True
        with lock:
            results.append(admitted)

    threads = [threading.Thread(target=consume) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == [False, True]


def test_the_payload_is_encrypted_not_merely_signed(link_keys, db_session, booking) -> None:
    issued = ticket_link_service.issue(db_session, booking_id=booking["id"], ttl_minutes=60)
    header = json.loads(base64.urlsafe_b64decode(issued.token.split(".")[0] + "=="))

    assert header["alg"] == "dir"
    assert header["enc"] == "A256GCM"
    assert len(issued.token.split(".")) == 5


def test_production_refuses_to_boot_without_a_link_key(monkeypatch) -> None:
    from app.core.config import Settings

    settings = Settings(environment="production", jwt_secret="x" * 40, ticket_link_key="")

    with pytest.raises(RuntimeError, match="TICKET_LINK_KEY"):
        settings.assert_startable()


def test_a_key_of_the_wrong_length_is_refused_rather_than_padded() -> None:
    short = base64.urlsafe_b64encode(b"too short").decode().rstrip("=")

    with pytest.raises(AppError) as raised:
        ticket_link_service._decode_key(short)

    assert raised.value.code == "ticket_link_misconfigured"


def test_a_cancelled_booking_cannot_be_admitted(
    client: TestClient, user_headers: dict, booking: dict, link_keys, db_session
) -> None:
    """The door must not admit a ticket whose seat is back on sale."""
    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]
    # Cancel the way a customer does, so the seats return and the row is real.
    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers).status_code == 200

    shown = client.get(f"/api/tickets/{token}")
    assert shown.status_code == 200
    assert shown.json()["status"] == "cancelled"

    refused = client.post(f"/api/tickets/{token}/admit")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "booking_cancelled"
    assert "cancelled" in refused.json()["error"]["message"].lower()
    # The refusal did not spend the link, so the door can be shown the reason again.
    assert client.get(f"/api/tickets/{token}").json()["admitted"] is False


def test_a_cancelled_booking_gets_no_new_link(
    client: TestClient, user_headers: dict, booking: dict, link_keys, db_session
) -> None:
    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=user_headers).status_code == 200

    refused = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "booking_cancelled"


def test_an_event_that_has_started_cannot_be_admitted(
    client: TestClient, user_headers: dict, booking: dict, link_keys, db_session
) -> None:
    from app.models.event import Event

    token = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers).json()["token"]
    event = db_session.get(Event, uuid.UUID(booking["event_id"]))
    assert event is not None
    event.starts_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()

    refused = client.post(f"/api/tickets/{token}/admit")

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "event_started"
    assert client.get(f"/api/tickets/{token}").json()["admitted"] is False


def test_a_link_is_not_minted_for_an_event_that_has_started(
    client: TestClient, user_headers: dict, booking: dict, link_keys, db_session
) -> None:
    """A pass minted after the doors open is worthless, and the holder finds out at the gate."""
    from app.models.event import Event

    row = db_session.get(Event, uuid.UUID(booking["event_id"]))
    assert row is not None
    row.starts_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    refused = client.post(f"/api/bookings/{booking['id']}/ticket-link", headers=user_headers)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "event_started"
    # The same words the door uses, so the two surfaces cannot drift apart.
    assert refused.json()["error"]["message"] == (
        "This event has already started, so the ticket cannot be admitted."
    )


def test_the_link_lives_to_the_event_not_to_a_flat_week(
    client: TestClient, booking: dict, link_keys, db_session
) -> None:
    """The booking's event is in 2030; a seven-day pass would be dead long before it.

    A flat week expired tickets for events further out than a week, so a customer
    with a confirmed booking was refused at the door by a link that had quietly
    stopped working.
    """
    issued = ticket_link_service.issue(db_session, booking_id=booking["id"])

    event_starts = datetime(2030, 1, 1, 18, 30, tzinfo=timezone.utc)
    assert issued.expires_at >= event_starts
    assert issued.expires_at > datetime.now(timezone.utc) + timedelta(days=7)


def test_a_link_for_a_near_event_still_outlives_the_booking(
    client: TestClient, admin_headers: dict, user_headers: dict, link_keys, db_session
) -> None:
    starts_at = datetime.now(timezone.utc) + timedelta(hours=2)
    event = client.post(
        "/api/events",
        headers=admin_headers,
        json={
            "event_code": "KATA-LINK-SOON",
            "name": "Soon Night",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": starts_at.isoformat(),
            "ticket_price": "100.00",
            "seats_total": 5,
        },
    ).json()
    booking = client.post(
        f"/api/events/{event['id']}/book", headers=user_headers, json={"tickets": 1}
    ).json()

    issued = ticket_link_service.issue(db_session, booking_id=booking["id"])

    # Not before the event, and not a week past it either: the event is the end.
    assert issued.expires_at >= starts_at
    assert issued.expires_at <= starts_at + timedelta(minutes=1)
