"""Changing an event leaves a record of who changed it and what it was before."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.change_log import ChangeLog
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor


def admin_headers(client: TestClient, db_session: Session) -> dict:
    db_session.add(
        User(
            email="log-admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "log-admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    _second_factor(client, headers)
    return headers


def event_payload(price: str = "500.00") -> dict:
    return {
        "event_code": f"LOG-{uuid.uuid4().hex[:8].upper()}",
        "name": "Logged Night",
        "venue": "Mysuru",
        "category": "concert",
        "starts_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "ticket_price": price,
        "seats_total": 10,
    }


def entries(db_session: Session, action: str) -> list[ChangeLog]:
    db_session.expire_all()
    return list(db_session.scalars(select(ChangeLog).where(ChangeLog.action == action)))


def test_creating_an_event_is_recorded(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    payload = event_payload()

    created = client.post("/api/events", json=payload, headers=admin).json()

    rows = entries(db_session, "event_created")
    assert len(rows) == 1
    assert str(rows[0].target_id) == created["id"]
    assert rows[0].actor_email == "log-admin@example.com"
    assert payload["event_code"] in rows[0].details


def test_changing_the_price_is_recorded_with_both_numbers(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    created = client.post("/api/events", json=event_payload("500.00"), headers=admin).json()

    client.put(f"/api/events/{created['id']}", json={"ticket_price": "750.00"}, headers=admin)

    price_rows = entries(db_session, "event_price_changed")
    assert len(price_rows) == 1
    assert "500.00" in price_rows[0].details
    assert "750.00" in price_rows[0].details
    assert len(entries(db_session, "event_updated")) == 1


def test_an_update_that_changes_nothing_is_not_recorded(client: TestClient, db_session: Session) -> None:
    """A log full of no-ops is a log nobody reads."""
    admin = admin_headers(client, db_session)
    created = client.post("/api/events", json=event_payload("500.00"), headers=admin).json()

    client.put(f"/api/events/{created['id']}", json={"name": "Logged Night"}, headers=admin)

    assert entries(db_session, "event_updated") == []


def test_deleting_an_event_is_recorded_before_it_is_gone(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    payload = event_payload()
    created = client.post("/api/events", json=payload, headers=admin).json()

    response = client.delete(f"/api/events/{created['id']}", headers=admin)

    assert response.status_code == 204
    rows = entries(db_session, "event_deleted")
    assert len(rows) == 1
    assert str(rows[0].target_id) == created["id"]
    assert payload["event_code"] in rows[0].details
