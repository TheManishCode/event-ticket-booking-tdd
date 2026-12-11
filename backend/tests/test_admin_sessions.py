"""An administrator can end a customer's sessions, and it is attributable."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.change_log import ChangeLog
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor

PASSWORD = "correct horse battery"


def admin_headers(client: TestClient, db_session: Session) -> dict:
    db_session.add(
        User(
            email="sessions-admin@example.com",
            password_hash=hash_password("admin password phrase"),
            role=ROLE_ADMIN,
        )
    )
    db_session.commit()
    token = client.post(
        "/api/auth/login",
        json={"email": "sessions-admin@example.com", "password": "admin password phrase"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    _second_factor(client, headers)
    return headers


def a_signed_in_customer(client: TestClient, db_session: Session) -> tuple[dict, dict]:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    login = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    user = db_session.scalars(select(User).where(User.email == "asha@example.com")).one()
    return {"Authorization": f"Bearer {login.json()['access_token']}"}, {"id": str(user.id)}


def test_revoking_a_users_sessions_signs_them_out_everywhere(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    customer, user = a_signed_in_customer(client, db_session)
    refresh = client.post("/api/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    cookie = {"refresh_token": refresh.cookies.get("refresh_token")}

    response = client.post(
        f"/api/admin/users/{user['id']}/sessions/revoke",
        json={"reason": "customer reported someone else in the account"},
        headers=admin,
    )

    assert response.status_code == 200
    assert response.json()["revoked"] >= 2
    assert client.post("/api/auth/refresh", cookies=cookie).status_code == 401


def test_the_reason_for_signing_someone_out_is_recorded(client: TestClient, db_session: Session) -> None:
    admin = admin_headers(client, db_session)
    _, user = a_signed_in_customer(client, db_session)

    client.post(
        f"/api/admin/users/{user['id']}/sessions/revoke",
        json={"reason": "customer reported someone else in the account"},
        headers=admin,
    )

    db_session.expire_all()
    entry = db_session.scalars(select(ChangeLog).where(ChangeLog.action == "user_sessions_revoked")).one()
    assert entry.actor_email == "sessions-admin@example.com"
    assert "someone else" in entry.details


def test_revoking_for_an_account_that_does_not_exist_is_a_404(client: TestClient, db_session: Session) -> None:
    import uuid

    admin = admin_headers(client, db_session)

    response = client.post(
        f"/api/admin/users/{uuid.uuid4()}/sessions/revoke",
        json={"reason": "customer reported someone else in the account"},
        headers=admin,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "USER_NOT_FOUND"
