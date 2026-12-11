"""An administrator's rights hang off a session that proved a second factor.

The rule is structural: it is a check inside the admin dependency, not a flag a
route has to remember to look at, so a new admin route cannot forget it.
"""

import logging
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.core.totp import code_for, counter_at
from app.models.user import ROLE_ADMIN, User
from app.services import session_service

PASSWORD = "admin password phrase"
ADMIN_ROUTE = "/api/admin/events/{event_id}/bookings"


def _admin(db_session: Session, *, with_factor: bool = False) -> User:
    user = User(
        email="second-factor-admin@example.com",
        password_hash=hash_password(PASSWORD),
        role=ROLE_ADMIN,
    )
    if with_factor:
        from datetime import datetime, timezone

        from app.core import totp

        user.totp_secret = totp.generate_secret()
        user.mfa_enabled_at = datetime.now(timezone.utc)
    db_session.add(user)
    db_session.commit()
    return user


def _sign_in(client: TestClient) -> dict:
    body = client.post(
        "/api/auth/login", json={"email": "second-factor-admin@example.com", "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {body.json()['access_token']}"}


def test_an_admin_without_a_second_factor_is_refused(client: TestClient, db_session: Session) -> None:
    _admin(db_session)

    response = client.get(ADMIN_ROUTE.format(event_id=uuid.uuid4()), headers=_sign_in(client))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MFA_REQUIRED_FOR_ADMIN"


def test_the_account_having_a_factor_is_not_enough(client: TestClient, db_session: Session) -> None:
    """A session opened with the password alone proves nothing, however the account is set up."""
    admin = _admin(db_session, with_factor=True)
    record = session_service.start(db_session, user_id=admin.id)
    db_session.commit()
    token = create_access_token(admin, record.id)

    response = client.get(
        ADMIN_ROUTE.format(event_id=uuid.uuid4()), headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MFA_REQUIRED_FOR_ADMIN"


def test_enrolling_a_factor_lets_the_session_that_did_it_through(
    client: TestClient, db_session: Session
) -> None:
    """The way back from the rule is the enrolment itself, not a second sign-in."""
    _admin(db_session)
    headers = _sign_in(client)
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    client.post(
        "/api/auth/mfa/enable", headers=headers, json={"code": code_for(secret, counter_at())}
    )

    response = client.get(ADMIN_ROUTE.format(event_id=uuid.uuid4()), headers=headers)

    assert response.status_code != 403, response.text


def test_signing_in_with_the_code_gets_through(client: TestClient, db_session: Session) -> None:
    _admin(db_session)
    headers = _sign_in(client)
    secret = client.post("/api/auth/mfa/setup", headers=headers).json()["secret"]
    client.post(
        "/api/auth/mfa/enable", headers=headers, json={"code": code_for(secret, counter_at())}
    )

    challenge = client.post(
        "/api/auth/login", json={"email": "second-factor-admin@example.com", "password": PASSWORD}
    ).json()
    assert "challenge_token" in challenge
    body = client.post(
        "/api/auth/mfa/challenge",
        json={
            "challenge_token": challenge["challenge_token"],
            "code": code_for(secret, counter_at() + 1),
        },
    ).json()
    response = client.get(
        ADMIN_ROUTE.format(event_id=uuid.uuid4()),
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )

    assert response.status_code != 403, response.text


def test_a_normal_user_is_still_told_it_needs_an_administrator(
    client: TestClient, user_headers: dict
) -> None:
    response = client.get(ADMIN_ROUTE.format(event_id=uuid.uuid4()), headers=user_headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_a_refused_admin_request_is_logged_with_its_reason(
    client: TestClient, user_headers: dict, caplog
) -> None:
    """A 403 nobody can see is a door that was pushed and left no mark."""
    with caplog.at_level(logging.WARNING, logger="app.security"):
        response = client.get(ADMIN_ROUTE.format(event_id=uuid.uuid4()), headers=user_headers)

    assert response.status_code == 403
    assert "admin_denied" in caplog.text
    assert "reason=not_an_administrator" in caplog.text
