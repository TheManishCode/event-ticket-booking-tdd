"""Money and seats: a charge cannot outlive its hold, and a failure gives the money back."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.booking import Booking
from app.models.hold import STATUS_HELD, Hold
from app.models.user import ROLE_ADMIN, User
from app.services import hold_service, payments
from tests.second_factor import enrol as _second_factor


class SlowGateway(payments.RecordingGateway):
    """A gateway that takes longer than the hold had left, and reaps while it thinks."""

    def __init__(self, *, during_charge=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.during_charge = during_charge

    def charge(self, intent: payments.PaymentIntent) -> payments.PaymentResult:
        if self.during_charge is not None:
            self.during_charge()
        return super().charge(intent)


@pytest.fixture(autouse=True)
def no_gateway():
    payments.set_gateway(None)
    yield
    payments.set_gateway(None)


@pytest.fixture
def buyer(client: TestClient) -> dict:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client: TestClient, db_session) -> dict:
    user = User(
        email="admin@example.com", password_hash=hash_password("admin password phrase"), role=ROLE_ADMIN
    )
    db_session.add(user)
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    _second_factor(client, {"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def event(client: TestClient, admin: dict) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": f"PAY-{uuid.uuid4().hex[:8].upper()}",
            "name": "Payment Kata",
            "venue": "Bengaluru",
            "category": "concert",
            "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "ticket_price": "500.00",
            "seats_total": 10,
        },
        headers=admin,
    )
    assert response.status_code == 201
    return response.json()


def _hold(client: TestClient, buyer: dict, event: dict, tickets: int = 2) -> dict:
    response = client.post(f"/api/events/{event['id']}/hold", json={"tickets": tickets}, headers=buyer)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_charge_slower_than_the_hold_does_not_lose_the_seats(
    client: TestClient, buyer: dict, event: dict, db_session, monkeypatch
) -> None:
    """The failure this guards: money taken, seat reaped out from under it."""
    monkeypatch.setattr(get_settings(), "hold_ttl_minutes", 0.02)  # 1.2 seconds
    hold = _hold(client, buyer, event)

    def reap_while_the_gateway_thinks() -> None:
        # Exactly what the reaper thread does, run mid-charge.
        hold_service.expire_due(db_session, event_id=uuid.UUID(event["id"]))

    payments.set_gateway(SlowGateway(during_charge=reap_while_the_gateway_thinks))
    original_expiry = datetime.fromisoformat(hold["expires_at"])

    response = client.post(f"/api/holds/{hold['id']}/confirm", headers=buyer)

    assert response.status_code == 201, response.text
    booking = response.json()
    assert booking["status"] == "confirmed"
    assert Decimal(str(booking["total_price"])) == Decimal("1000.00")
    # The seats stayed sold: the hold was extended before the gateway was asked,
    # so the reap found nothing to take back.
    refreshed = client.get(f"/api/events/{event['id']}").json()
    assert refreshed["seats_available"] == 8
    # And the hold was pushed out past the charge, so the deadline the person was
    # given is not the one that decided whether they got the seat.
    db_session.expire_all()
    extended = db_session.get(Hold, uuid.UUID(hold["id"])).expires_at
    window = timedelta(minutes=get_settings().payment_window_minutes)
    assert extended >= original_expiry + window - timedelta(seconds=30)


def test_a_successful_charge_is_recorded_on_the_booking(
    client: TestClient, buyer: dict, event: dict, db_session
) -> None:
    gateway = payments.RecordingGateway()
    payments.set_gateway(gateway)
    hold = _hold(client, buyer, event)

    response = client.post(f"/api/holds/{hold['id']}/confirm", headers=buyer)

    assert response.status_code == 201, response.text
    assert len(gateway.charges) == 1
    assert gateway.charges[0].amount == Decimal("1000.00")
    assert gateway.charges[0].idempotency_key == f"hold:{hold['id']}"
    db_session.expire_all()
    booking = db_session.get(Booking, uuid.UUID(response.json()["id"]))
    assert booking.payment_reference == gateway.results[0].reference
    assert booking.payment_reference


@pytest.mark.seat_mismatch_expected
def test_a_failed_booking_after_a_successful_charge_is_refunded(
    client: TestClient, buyer: dict, event: dict, db_session
) -> None:
    """Rare, and the one nobody exercises: the money moved and the row did not."""
    gateway = payments.RecordingGateway()
    payments.set_gateway(gateway)
    hold = _hold(client, buyer, event)

    # A booking already claims this hold, so the unique constraint refuses the
    # insert after the charge has gone through. The row is written straight to the
    # table on purpose, which is why this test is marked as one where the seat
    # arithmetic is not expected to add up: the point is a failed insert, and a
    # booking made properly could not be made twice.
    db_session.add(
        Booking(
            user_id=uuid.UUID(client.get("/api/auth/me", headers=buyer).json()["id"]),
            event_id=uuid.UUID(event["id"]),
            tickets=1,
            unit_price=Decimal("500.00"),
            total_price=Decimal("500.00"),
            status="confirmed",
            hold_id=uuid.UUID(hold["id"]),
        )
    )
    db_session.commit()

    response = client.post(f"/api/holds/{hold['id']}/confirm", headers=buyer)

    assert response.status_code == 409
    assert len(gateway.charges) == 1
    assert gateway.refunds == [(gateway.results[0].reference, Decimal("1000.00"))]
    # And the hold is back where it was, so nothing was silently consumed.
    db_session.expire_all()
    assert db_session.get(Hold, uuid.UUID(hold["id"])).status == STATUS_HELD


def test_a_declined_card_keeps_the_seats_and_can_be_retried(
    client: TestClient, buyer: dict, event: dict
) -> None:
    payments.set_gateway(payments.RecordingGateway(outcome=payments.STATUS_DECLINED))
    hold = _hold(client, buyer, event)

    declined = client.post(f"/api/holds/{hold['id']}/confirm", headers=buyer)

    assert declined.status_code == 402
    assert declined.json()["error"]["code"] == "PAYMENT_DECLINED"
    assert "declined" in declined.json()["error"]["message"].lower()
    assert "still held" in declined.json()["error"]["message"].lower()

    # The same hold, another card: no seat picked again, and the second attempt
    # charges under its own key because the first never charged anything.
    payments.set_gateway(payments.RecordingGateway())
    retried = client.post(f"/api/holds/{hold['id']}/confirm", headers=buyer)

    assert retried.status_code == 201, retried.text
