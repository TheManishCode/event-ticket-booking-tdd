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
