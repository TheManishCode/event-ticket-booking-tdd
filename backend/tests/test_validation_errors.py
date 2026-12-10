"""A rejected payload must say which field, in words a customer can act on."""

from fastapi.testclient import TestClient


def test_a_bad_registration_names_both_fields_in_plain_words(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register", json={"email": "not-an-email", "password": "short"}
    )

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"error"}, "the envelope every other failure uses"
    error = body["error"]
    assert error["code"] == "VALIDATION_ERROR"
    fields = error["details"]["fields"]
    assert set(fields) == {"email", "password"}
    assert "email" in fields["email"].lower() or "@" in fields["email"]
    assert fields["password"] == "Use at least 15 characters."
    # Pydantic's own vocabulary is not a customer's.
    for sentence in fields.values():
        assert "value_error" not in sentence
        assert "loc" not in sentence


def test_a_missing_field_says_it_is_required(client: TestClient) -> None:
    response = client.post("/api/auth/register", json={"email": "asha@example.com"})

    assert response.status_code == 422
    fields = response.json()["error"]["details"]["fields"]
    assert fields["password"] == "This is required."


def test_the_message_agrees_with_the_number_of_bad_fields(client: TestClient) -> None:
    one = client.post("/api/auth/register", json={"email": "asha@example.com", "password": "short"})
    two = client.post("/api/auth/register", json={"email": "bad", "password": "short"})

    assert one.json()["error"]["message"] == "Check the highlighted field and try again."
    assert two.json()["error"]["message"] == "Check the highlighted fields and try again."
