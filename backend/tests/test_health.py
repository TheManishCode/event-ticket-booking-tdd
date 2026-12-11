"""The service answers a liveness probe, and means it."""

import logging

from fastapi.testclient import TestClient

from app.core.db import get_session


class _DeadSession:
    """What a request gets when the database is not reachable."""

    def execute(self, *args, **kwargs):
        raise RuntimeError("the database is not reachable")


def _break_the_database(client: TestClient) -> None:
    client.app.dependency_overrides[get_session] = _DeadSession


def _fix_the_database(client: TestClient, working) -> None:
    client.app.dependency_overrides[get_session] = lambda: working


def test_health_reports_the_database_it_can_reach(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}


def test_health_refuses_to_call_a_broken_process_healthy(client: TestClient, caplog) -> None:
    """A probe that never touches the database keeps a broken instance in rotation."""
    _break_the_database(client)

    with caplog.at_level(logging.WARNING, logger="app"):
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
    assert "health_check_failed" in caplog.text
    assert "dependency=database" in caplog.text
    # The reason is logged for us, not handed to whoever can reach the port.
    assert "not reachable" not in response.text


def test_the_service_still_answers_while_its_database_is_down(client: TestClient) -> None:
    """The probe has to answer at all: a crash here reads as a dead process, not a sick one."""
    _break_the_database(client)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
