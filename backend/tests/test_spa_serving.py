"""One origin: the API serves the built app, and the API still wins.

A split origin makes the refresh cookie third-party, which Safari blocks, so the
frontend and the API have to share an origin in production. That means this app
serves the built files, and the ordering of the catch-all against the routers is
the thing that decides whether the app works or returns HTML where JSON belongs.
"""

import pathlib

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_session
from app.main import create_app


@pytest.fixture
def dist(tmp_path: pathlib.Path, monkeypatch) -> pathlib.Path:
    """A stand-in for `frontend/dist`, with one hashed asset and an index."""
    built = tmp_path / "dist"
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text("<!doctype html><title>Kata Tickets</title>", encoding="utf-8")
    (built / "assets" / "index-abc123.js").write_text("console.log('app')", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "frontend_dist", str(built))
    return built


@pytest.fixture
def spa_client(dist: pathlib.Path, db_session) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_the_root_serves_the_app(spa_client: TestClient) -> None:
    response = spa_client.get("/")

    assert response.status_code == 200
    assert "Kata Tickets" in response.text
    assert response.headers["content-type"].startswith("text/html")


def test_a_client_side_route_serves_the_app_not_a_404(spa_client: TestClient) -> None:
    """/bookings is a route in the browser, and a reload there must not 404."""
    response = spa_client.get("/bookings")

    assert response.status_code == 200
    assert "Kata Tickets" in response.text


def test_a_hashed_asset_is_served_with_its_own_type(spa_client: TestClient) -> None:
    response = spa_client.get("/assets/index-abc123.js")

    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert "console.log" in response.text


def test_an_api_route_still_wins_over_the_catch_all(spa_client: TestClient) -> None:
    response = spa_client.get("/api/events")

    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_an_unknown_api_path_answers_json_not_the_app_shell(spa_client: TestClient) -> None:
    """The classic failure: a catch-all that swallows the API and returns HTML."""
    response = spa_client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert "text/html" not in response.headers["content-type"]


def test_a_path_cannot_walk_out_of_the_dist_directory(spa_client: TestClient) -> None:
    response = spa_client.get("/assets/../../../../etc/passwd")

    # Whatever happens, it is not the file on the other side of the traversal.
    assert "root:" not in response.text


def test_nothing_is_served_when_no_build_is_configured(client: TestClient) -> None:
    """Without a build, this is an API: an unknown path is a 404, not an empty page."""
    response = client.get("/bookings")

    assert response.status_code == 404


def test_health_is_the_health_handler_not_the_app_shell(spa_client: TestClient) -> None:
    """/health is registered after the routers, so it is the catch-all's first victim."""
    response = spa_client.get("/health")

    assert response.status_code == 200
    # The health handler's own answer, whatever it checks: the point of this test
    # is that the catch-all did not answer with the app shell.
    assert response.json()["status"] == "ok"
    assert "text/html" not in response.headers["content-type"]


def test_a_hold_route_answers_as_the_api_not_as_a_missing_endpoint(spa_client: TestClient) -> None:
    """The hold router is included last, and the shell must not swallow it."""
    response = spa_client.get("/api/holds/00000000-0000-0000-0000-000000000000")

    assert response.status_code != 200
    assert response.json()["error"]["code"] != "NOT_FOUND", "the hold route never ran"
    assert "text/html" not in response.headers["content-type"]


@pytest.fixture
def production_spa_client(dist: pathlib.Path, db_session, monkeypatch) -> TestClient:
    """A production process with a build: the docs are off, and the shell must not cover for them."""
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JWT_SECRET", "a-production-signing-key-that-is-long-enough-123456")
    monkeypatch.setenv("TICKET_LINK_KEY", "a-production-ticket-link-key-1234567890")
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "")
    get_settings.cache_clear()
    monkeypatch.setattr(get_settings(), "frontend_dist", str(dist))
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_closed_docs_are_absent_rather_than_answered_by_the_shell(
    production_spa_client: TestClient, path: str
) -> None:
    """A closed docs route that returns the app shell looks like the docs being served."""
    response = production_spa_client.get(path)

    assert response.status_code == 404
    assert "text/html" not in response.headers["content-type"]


def test_the_shell_is_not_served_to_a_client_that_did_not_ask_for_html(
    spa_client: TestClient,
) -> None:
    response = spa_client.get("/bookings", headers={"Accept": "application/json"})

    assert response.status_code == 404
    assert "text/html" not in response.headers["content-type"]
