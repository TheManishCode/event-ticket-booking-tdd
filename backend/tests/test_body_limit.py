"""A request body bigger than the service reads is refused before a route sees it."""

from fastapi.testclient import TestClient

from app.core.config import get_settings


def test_an_oversized_body_is_refused_with_the_error_envelope(client: TestClient) -> None:
    limit = get_settings().max_request_body_bytes
    payload = {"email": "asha@example.com", "password": "x" * (limit + 1024)}

    response = client.post("/api/auth/login", json=payload)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_an_ordinary_body_still_reaches_the_route(client: TestClient) -> None:
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": "correct horse battery"})

    response = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    )

    assert response.status_code == 200


def test_a_body_just_under_the_cap_is_not_refused(client: TestClient) -> None:
    """The cap has to be a cap, not a guess about which requests look big."""
    limit = get_settings().max_request_body_bytes
    padding = "x" * (limit - 200)
    payload = {"email": f"{padding}@example.com", "password": "correct horse battery"}
    body = __import__("json").dumps(payload)
    assert len(body) < limit

    response = client.post(
        "/api/auth/login", content=body, headers={"content-type": "application/json"}
    )

    # Refused for being a bad address, not for being big.
    assert response.status_code != 413


def test_a_chunked_body_without_a_declared_length_is_counted_too(client: TestClient) -> None:
    """A body that never declares its size must not be read to the end before judging it."""
    limit = get_settings().max_request_body_bytes

    def chunks():
        for _ in range(limit // 1024 + 8):
            yield b"x" * 1024

    response = client.post(
        "/api/auth/login", content=chunks(), headers={"content-type": "application/json"}
    )

    assert response.status_code == 413
