"""The simulated provider, and the webhook that follows a payment.

What these pin: the charge is a real step that can be refused, its reference says
SIMULATED so nothing can mistake it for money, a declined card leaves the seats
held rather than eating them, a webhook is only believed when it is signed, and
the second delivery of an event changes nothing.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.models.payment_webhook_event import PaymentWebhookEvent
from app.services import payments, webhook_signature
from app.services.payments_simulated import SimulatedGateway

GOOD_CARD = "4242424242424242"
DECLINED_CARD = "4000000000000002"


def make_event(client: TestClient, admin_headers: dict, seats: int = 5, price: str = "500.00") -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"PAY-{uuid.uuid4().hex[:8].upper()}",
            "name": "Payment Night",
            "venue": "Mysuru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "ticket_price": price,
            "seats_total": seats,
        },
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def hold(client: TestClient, headers: dict, event: dict, tickets: int = 1) -> dict:
    response = client.post(f"/api/events/{event['id']}/hold", json={"tickets": tickets}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def signed(body: bytes, *, secret: str | None = None, timestamp: int | None = None) -> dict:
    key = secret if secret is not None else get_settings().payment_webhook_secret
    return {
        "Content-Type": "application/json",
        "X-Simulated-Signature": webhook_signature.sign(key, body, timestamp=timestamp),
    }


def event_body(booking_id: str, *, event_id: str | None = None, kind: str = "payment.succeeded") -> bytes:
    return json.dumps(
        {
            "id": event_id or f"evt_{uuid.uuid4().hex[:12]}",
            "type": kind,
            "data": {"booking_id": booking_id, "reference": "SIMULATED-TEST", "amount": "500.00"},
        }
    ).encode()


def test_simulated_charge_stamps_its_reference(client, admin_headers, user_headers):
    event = make_event(client, admin_headers)
    held = hold(client, user_headers, event)
    response = client.post(f"/api/holds/{held['id']}/confirm", headers=user_headers)
    assert response.status_code == 201, response.text
    assert response.json()["payment_reference"].startswith("SIMULATED-")


def test_declined_card_keeps_the_seats_held(client, admin_headers, user_headers):
    event = make_event(client, admin_headers)
    held = hold(client, user_headers, event)
    refused = client.post(
        f"/api/holds/{held['id']}/confirm",
        json={"payment_method": DECLINED_CARD},
        headers=user_headers,
    )
    assert refused.status_code == 402
    assert refused.json()["error"]["code"] == "PAYMENT_DECLINED"
    # The hold is still open and the seats are still held: a decline costs the
    # buyer a card, not their place in the queue.
    still_open = client.get(f"/api/holds/{held['id']}", headers=user_headers)
    assert still_open.json()["status"] == "held"
    assert client.get(f"/api/events/{event['id']}").json()["seats_available"] == event["seats_total"] - 1
    retried = client.post(
        f"/api/holds/{held['id']}/confirm",
        json={"payment_method": GOOD_CARD},
        headers=user_headers,
    )
    assert retried.status_code == 201, retried.text


def test_a_card_that_is_not_a_demo_card_says_so(client, admin_headers, user_headers):
    event = make_event(client, admin_headers)
    held = hold(client, user_headers, event)
    refused = client.post(
        f"/api/holds/{held['id']}/confirm",
        json={"payment_method": "1234123412341234"},
        headers=user_headers,
    )
    assert refused.status_code == 402
    assert "demo cards" in refused.json()["error"]["message"]


def test_an_unsigned_webhook_is_refused(client):
    body = event_body(str(uuid.uuid4()))
    response = client.post("/api/payments/webhook", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "webhook_signature_invalid"


def test_a_webhook_signed_with_another_secret_is_refused(client):
    body = event_body(str(uuid.uuid4()))
    response = client.post(
        "/api/payments/webhook", content=body, headers=signed(body, secret="not-the-key")
    )
    assert response.status_code == 400


def test_a_stale_webhook_is_refused(client):
    body = event_body(str(uuid.uuid4()))
    old = int(datetime.now(timezone.utc).timestamp()) - 3600
    response = client.post("/api/payments/webhook", content=body, headers=signed(body, timestamp=old))
    assert response.status_code == 400


def test_a_repeat_of_the_same_event_changes_nothing(client, db_session):
    body = event_body(str(uuid.uuid4()))
    first = client.post("/api/payments/webhook", content=body, headers=signed(body))
    second = client.post("/api/payments/webhook", content=body, headers=signed(body))
    assert first.status_code == 200 and first.json()["duplicate"] is False
    assert second.status_code == 200 and second.json()["duplicate"] is True
    assert db_session.query(PaymentWebhookEvent).count() == 1


def test_a_webhook_fills_a_reference_that_is_missing(client, admin_headers, user_headers, db_session):
    event = make_event(client, admin_headers)
    held = hold(client, user_headers, event)
    booking = client.post(f"/api/holds/{held['id']}/confirm", headers=user_headers).json()
    from app.models.booking import Booking

    row = db_session.get(Booking, uuid.UUID(booking["id"]))
    row.payment_reference = None
    db_session.commit()

    body = event_body(booking["id"])
    assert client.post("/api/payments/webhook", content=body, headers=signed(body)).status_code == 200
    db_session.expire_all()
    assert db_session.get(Booking, uuid.UUID(booking["id"])).payment_reference == "SIMULATED-TEST"


def test_no_gateway_is_skipped_not_faked(client, admin_headers, user_headers):
    event = make_event(client, admin_headers)
    held = hold(client, user_headers, event)
    payments.set_gateway(None)
    try:
        response = client.post(f"/api/holds/{held['id']}/confirm", headers=user_headers)
    finally:
        payments.set_gateway(SimulatedGateway())
    assert response.status_code == 201
    # Nothing was charged, and the booking says so by carrying no reference.
    assert response.json()["payment_reference"] is None
