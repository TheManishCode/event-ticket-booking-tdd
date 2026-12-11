"""Every refusal answers in the same envelope, whatever the method was."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def _envelope(response) -> dict:
    body = response.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) >= {"code", "message"}
    return body["error"]


def test_an_unknown_path_is_missing_whatever_the_method(client: TestClient) -> None:
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        response = client.request(method, "/api/does-not-exist")
        assert response.status_code == 404, (method, response.text)
        assert _envelope(response)["code"] == "NOT_FOUND"


def test_a_real_path_with_the_wrong_method_keeps_405_and_says_which_it_accepts(client: TestClient) -> None:
    response = client.request("DELETE", "/api/events")

    assert response.status_code == 405
    error = _envelope(response)
    assert error["code"] == "METHOD_NOT_ALLOWED"
    assert "GET" in error["message"]


def test_health_answers_a_write_with_the_envelope_too(client: TestClient) -> None:
    response = client.post("/health")

    assert response.status_code == 405
    assert _envelope(response)["code"] == "METHOD_NOT_ALLOWED"


@pytest.fixture
def app_with_a_built_frontend(tmp_path, monkeypatch):
    """The deployed shape: the SPA catch-all is registered, which used to swallow writes."""
    (tmp_path / "index.html").write_text("<html><body>app</body></html>", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "frontend_dist", str(tmp_path))
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_with_the_app_shell_served_a_write_to_an_unknown_path_is_still_missing(
    app_with_a_built_frontend: TestClient,
) -> None:
    """The auditor's finding: POST to an unclaimed path answered 405 and a bare `detail`."""
    for method in ("POST", "PUT", "DELETE"):
        response = app_with_a_built_frontend.request(method, "/api/does-not-exist", json={})
        assert response.status_code == 404, (method, response.text)
        assert _envelope(response)["code"] == "NOT_FOUND"


def test_the_app_shell_is_still_served_to_a_browser_navigation(
    app_with_a_built_frontend: TestClient,
) -> None:
    response = app_with_a_built_frontend.get("/bookings", headers={"accept": "text/html"})

    assert response.status_code == 200
    assert "app" in response.text
