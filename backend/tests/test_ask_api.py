"""The question endpoint: answers with citations, and refuses when it should."""

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User
from tests.second_factor import enrol as _second_factor


@pytest.fixture
def seeded(client: TestClient, db_session) -> None:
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
    client.post(
        "/api/events",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "event_code": "KATA-ASK-1",
            "name": "Monsoon Sessions",
            "venue": "Mysuru",
            "category": "concert",
            "starts_at": "2030-02-14T18:30:00+00:00",
            "ticket_price": "750.00",
            "seats_total": 20,
        },
    )


def test_a_policy_question_comes_back_with_citations(client: TestClient, seeded) -> None:
    response = client.post("/api/ask", json={"question": "how long do you hold seats for?"})

    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is False
    assert body["citations"]
    assert body["citations"][0]["source"].startswith("policy:")
    assert body["citations"][0]["snippet"]


def test_an_event_question_finds_the_event_row(client: TestClient, seeded) -> None:
    response = client.post("/api/ask", json={"question": "when is the monsoon sessions?"})

    assert response.status_code == 200
    body = response.json()
    assert any(citation["source"] == "event:KATA-ASK-1" for citation in body["citations"])


def test_a_question_outside_the_corpus_is_refused_with_no_citations(client: TestClient, seeded) -> None:
    response = client.post("/api/ask", json={"question": "do you sell laptop insurance?"})

    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is True
    assert body["citations"] == []
    assert "don't have" in body["answer"].lower()


def test_an_empty_question_is_rejected_before_retrieval(client: TestClient, seeded) -> None:
    assert client.post("/api/ask", json={"question": "   "}).status_code == 422
    assert client.post("/api/ask", json={"question": "x" * 500}).status_code == 422
