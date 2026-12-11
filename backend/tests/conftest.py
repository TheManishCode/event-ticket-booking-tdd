"""Test fixtures: a real PostgreSQL database, isolated per test, and an API client."""

import logging
import os
from collections.abc import Iterator

# The in-process hold reaper is a background thread; tests drive it explicitly
# instead, so nothing reaps behind a test's back.
os.environ.setdefault("REAPER_ENABLED", "false")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, get_session
from app.core.rate_limit import (
    account_backoff,
    address_failures,
    booking_limiter,
    login_limiter,
    public_limiter,
    register_email_limiter,
    reset_email_limiter,
)
from app.main import create_app
from tests.second_factor import enrol as _second_factor


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Stop logging once the run is over, so the embedded database can exit quietly.

    pgserver writes one line from an atexit handler, and that handler runs after
    pytest has closed the streams it captured, so the line lands as a
    "Logging error" traceback in an otherwise green run. The line is harmless and
    there is nowhere for it to go; what it costs is that a real error printed the
    same way would be missed. Turning logging off at the end of the session is
    the narrow fix: nothing is dropped that a person was still going to read.
    """
    logging.disable(logging.CRITICAL)


@pytest.fixture(scope="session")
def database_url() -> str:
    """Use TEST_DATABASE_URL when set; otherwise start a throwaway local PostgreSQL.

    CI sets TEST_DATABASE_URL to the service container. Locally, the embedded
    server from the `pgserver` package keeps the test suite a single command.
    """
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        return _with_psycopg_driver(url)
    import tempfile

    import pgserver

    directory = tempfile.mkdtemp(prefix="kata-pg-")
    server = pgserver.get_server(directory, cleanup_mode=None)
    return _with_psycopg_driver(server.get_uri())


def _with_psycopg_driver(url: str) -> str:
    """Pin the psycopg 3 driver so the URL does not silently resolve to psycopg2."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


@pytest.fixture(scope="session")
def engine(database_url: str):
    eng = create_engine(database_url, future=True)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def no_breach_check(monkeypatch):
    """Keep the suite off the network: the breach check has its own tests.

    It is on in production and it makes an outbound request per password set, so a
    test that reaches it either waits for the timeout or depends on somebody
    else's service being up. The tests that are about the check turn it back on and
    answer the request themselves.
    """
    from app.core.config import get_settings

    monkeypatch.setenv("BREACH_CHECK_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def no_login_pause(monkeypatch):
    """The progressive delay is a real sleep in production and a recorded value in tests.

    A test that types fifty wrong passwords would otherwise spend minutes in
    `time.sleep`; the delay's size is asserted directly instead.
    """
    from app.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "_pause", lambda seconds: None)
    # The response floor is a real sleep in production and a no-op here: a test
    # that makes twenty reset requests would otherwise spend seven seconds in it.
    # The floor's size is asserted directly in its own test.
    monkeypatch.setattr(auth_router, "_sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def clean_database(engine) -> Iterator[None]:
    """Start every test from empty tables, whatever the previous test left behind."""
    login_limiter.reset()
    public_limiter.reset()
    booking_limiter.reset()
    reset_email_limiter.reset()
    register_email_limiter.reset()
    address_failures.reset()
    account_backoff.reset()
    yield
    tables = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    if tables:
        with engine.begin() as conn:
            conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def seats_add_up_after_every_test(engine, request) -> Iterator[None]:
    """Check the seat invariant on every event every test leaves behind.

    A test that asserts its own numbers cannot notice a path it never thought to
    exercise. This checks the relationship instead, for whatever rows the test
    touched, so a state change that takes a seat and never gives it back fails
    here even in a test that was written about something else.
    """
    yield
    if request.node.get_closest_marker("seat_mismatch_expected"):
        # The test is about a corrupted count, so a broken count is the setup.
        return
    from tests.invariants import assert_seats_add_up

    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    check = factory()
    try:
        for event_id in check.scalars(text("SELECT id FROM events")):
            assert_seats_add_up(check, event_id)
    finally:
        check.close()


@pytest.fixture
def db_session(engine) -> Iterator[Session]:
    """A session per test, for tests that need to arrange rows directly."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def admin_headers(client: TestClient, db_session) -> dict:
    """A signed-in administrator, for the tests that need one to create events."""
    from app.core.security import hash_password
    from app.models.user import ROLE_ADMIN, User

    admin = User(
        email="admin@example.com",
        password_hash=hash_password("admin password phrase"),
        role=ROLE_ADMIN,
    )
    db_session.add(admin)
    db_session.commit()
    token = client.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "admin password phrase"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    # The admin routes need a session that proved a second factor, so enrol one and
    # keep the session that did it: the same road a real administrator walks.
    _second_factor(client, headers)
    return headers


@pytest.fixture
def user_headers(client: TestClient) -> dict:
    """A signed-in buyer."""
    client.post(
        "/api/auth/register",
        json={"email": "asha@example.com", "password": "correct horse battery"},
    )
    token = client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse battery"}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
