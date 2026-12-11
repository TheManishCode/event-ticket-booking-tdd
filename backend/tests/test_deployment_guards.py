"""What a deployed process must not do: publish its map, or seed itself an admin.

Both guards key off ENVIRONMENT, which is why the settings cache is cleared
around every test here.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.db import get_session
from app.main import create_app
from app.models.event import Event
from app.models.user import ROLE_ADMIN, ROLE_USER, User
from scripts import seed

PRODUCTION_SECRET = "a-production-signing-key-that-is-long-enough-123456"


@pytest.fixture
def as_environment(monkeypatch):
    """Set ENVIRONMENT for one test, and restore the settings cache afterwards."""

    def apply(value: str) -> None:
        monkeypatch.setenv("ENVIRONMENT", value)
        get_settings.cache_clear()

    yield apply
    get_settings.cache_clear()


@pytest.fixture
def seed_into(db_session: Session, engine, monkeypatch):
    """Point the seed at the test database instead of the configured one."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(seed, "get_session_factory", lambda: factory)
    return db_session


def count(session: Session, model) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_the_seed_writes_nothing_in_production(as_environment, seed_into, monkeypatch, capsys) -> None:
    as_environment("production")
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "a-real-operator-password")

    assert seed.main() == 0

    assert count(seed_into, User) == 0
    assert count(seed_into, Event) == 0
    assert "not run" in capsys.readouterr().out


def test_the_seed_creates_no_administrator_without_an_operator_password(
    as_environment, seed_into, monkeypatch, capsys
) -> None:
    as_environment("development")
    monkeypatch.delenv("SEED_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")

    assert seed.main() == 0

    seed_into.expire_all()
    assert seed_into.scalar(select(User).where(User.role == ROLE_ADMIN)) is None
    assert "SEED_ADMIN_PASSWORD" in capsys.readouterr().out


def test_development_seeds_the_demo_buyer_and_that_buyer_can_sign_in(
    as_environment, seed_into, monkeypatch, client: TestClient
) -> None:
    """The README's `docker compose up` promise, which a missing admin secret must not break."""
    as_environment("development")
    monkeypatch.delenv("SEED_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("SEED_ADMIN_EMAIL", raising=False)

    assert seed.main() == 0

    seed_into.expire_all()
    buyer = seed_into.scalar(select(User).where(User.email == "asha@kata.dev"))
    assert buyer is not None and buyer.role == ROLE_USER
    signed_in = client.post(
        "/api/auth/login", json={"email": "asha@kata.dev", "password": "user-password-123"}
    )
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["user"]["email"] == "asha@kata.dev"


def test_the_seed_creates_the_administrator_the_operator_asked_for(
    as_environment, seed_into, monkeypatch
) -> None:
    as_environment("development")
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "ops@example.com")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "a-real-operator-password")

    assert seed.main() == 0

    seed_into.expire_all()
    admin = seed_into.scalar(select(User).where(User.email == "ops@example.com"))
    assert admin is not None and admin.role == ROLE_ADMIN
    # The buyer and the operator: nobody else.
    assert count(seed_into, User) == 2
    # Events need an owner, so a full seed is the proof the administrator landed.
    assert count(seed_into, Event) == 6


def test_the_api_map_is_not_served_outside_development(as_environment, monkeypatch, db_session) -> None:
    as_environment("production")
    monkeypatch.setenv("JWT_SECRET", PRODUCTION_SECRET)
    monkeypatch.setenv("TICKET_LINK_KEY", "c2VlZC1rZXktZm9yLXRlc3RzLW9ubHktMzJieXRlcw")
    get_settings.cache_clear()

    app = create_app()
    # A production process still has a database; /health now asks it a question,
    # so this hands the app the test one rather than proving the map is hidden by
    # breaking the dependency the app legitimately needs.
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as production_client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert production_client.get(path).status_code == 404, path
        # The app still works: this hides the map, it does not disable the API.
        assert production_client.get("/health").status_code == 200


def test_the_api_map_is_served_in_development(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200
