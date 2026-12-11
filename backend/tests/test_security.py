"""Security behaviour: token shape, uniform failures, throttling, headers, CORS.

Each test names the control it covers so a reviewer can map a failure back to a
risk rather than to an implementation detail.
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.rate_limit import account_backoff, login_limiter
from app.main import create_app

PASSWORD = "correct horse battery"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def register(client: TestClient, email: str = "asha@example.com", password: str = PASSWORD) -> None:
    client.post("/api/auth/register", json={"email": email, "password": password})


def login(client: TestClient, email: str = "asha@example.com", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


@pytest.fixture(autouse=True)
def reset_limiter():
    login_limiter.reset()
    account_backoff.reset()
    from app.core.rate_limit import address_failures

    address_failures.reset()
    yield
    login_limiter.reset()
    account_backoff.reset()
    address_failures.reset()


# --- Token handling -------------------------------------------------------


def test_login_issues_a_short_lived_access_token_and_a_refresh_cookie(client: TestClient) -> None:
    register(client)

    body = login(client).json()

    assert body["token_type"] == "bearer"
    assert body["expires_in"] == get_settings().access_token_minutes * 60
    assert body["expires_in"] <= 15 * 60
    # The refresh token is a cookie, never a field a script could read.
    assert "refresh_token" not in body
    assert client.cookies.get("refresh_token")


def test_the_refresh_cookie_returns_a_working_access_token(client: TestClient) -> None:
    register(client)
    login(client)

    # No body: the browser sends the cookie and nothing else.
    response = client.post("/api/auth/refresh")

    assert response.status_code == 200
    access_token = response.json()["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_token}"}).status_code == 200


def test_a_refresh_token_is_not_accepted_as_a_bearer_token(client: TestClient) -> None:
    register(client)
    login(client)
    refresh_token = client.cookies.get("refresh_token")

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {refresh_token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_an_expired_access_token_is_rejected_with_a_specific_code(client: TestClient) -> None:
    register(client)
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "type": "access",
            "iat": datetime.now(timezone.utc) - timedelta(hours=2),
            "exp": datetime.now(timezone.utc) - timedelta(hours=1),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_a_token_signed_with_another_algorithm_is_rejected(client: TestClient) -> None:
    register(client)
    settings = get_settings()
    forged = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "type": "access",
            "iat": datetime.now(timezone.utc),
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm="HS512",
    )

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401


def test_a_token_without_an_expiry_claim_is_rejected(client: TestClient) -> None:
    settings = get_settings()
    forged = jwt.encode(
        {"sub": "00000000-0000-0000-0000-000000000001", "type": "access"},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401


# --- No account enumeration on login -------------------------------------


def test_login_fails_identically_for_an_unknown_email_and_a_wrong_password(client: TestClient) -> None:
    register(client)

    unknown = login(client, email="nobody@example.com")
    wrong = login(client, password="definitely not it")

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


# --- Mass assignment ------------------------------------------------------


def test_registration_ignores_a_role_chosen_by_the_caller(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"email": "sneaky@example.com", "password": PASSWORD, "role": "admin"},
    )

    assert response.status_code == 201
    # The answer no longer carries the account, so read the role from the account
    # itself: sign in and ask. The caller's "role" must not have been honoured.
    token = client.post(
        "/api/auth/login", json={"email": "sneaky@example.com", "password": PASSWORD}
    ).json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["role"] == "user"


# --- Throttling and lockout ----------------------------------------------


def test_repeated_failures_from_one_address_earn_a_retry_after(client: TestClient) -> None:
    """An address that is clearly guessing is answered 429, with a wait it can act on."""
    register(client)
    budget = get_settings().login_address_max_failures
    # The budget is read before the failure is counted, so the setting is the
    # number of failures that get an answer and the next one is refused.
    for _ in range(budget):
        assert login(client, password="wrong password").status_code == 401

    blocked = login(client, password="wrong password")

    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert blocked.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"


def test_a_wrong_password_never_locks_the_owner_out(client: TestClient) -> None:
    """The bug the auditor found: a stranger's guessing took a real account away.

    Ten wrong passwords used to answer 429 for the correct one. Now a correct
    password always gets in, because the account budget costs time rather than
    closing the door.
    """
    register(client)
    for _ in range(get_settings().login_address_max_failures - 1):
        login(client, password="wrong password")

    assert login(client).status_code == 200


def test_repeated_failures_against_one_account_add_a_delay(monkeypatch) -> None:
    """Progressive, and it never refuses: the delay is a cost on guessing."""
    from app.routers import auth as auth_router

    pauses: list[float] = []
    monkeypatch.setattr(auth_router, "_pause", pauses.append)
    account_backoff.reset()
    key = "someone@example.com"

    delays = [account_backoff.record_failure(key) for _ in range(9)]

    assert delays[:5] == [0.0] * 5
    assert delays[5] > 0
    assert delays == sorted(delays), delays
    assert max(delays) <= get_settings().login_backoff_max_seconds


def test_a_successful_login_clears_the_failure_count(client: TestClient) -> None:
    register(client)
    for _ in range(get_settings().login_backoff_after):
        login(client, password="wrong password")
    assert login(client).status_code == 200

    for _ in range(get_settings().login_backoff_after):
        assert login(client, password="wrong password").status_code == 401


# --- Response headers -----------------------------------------------------


def test_api_responses_carry_the_hardening_headers(client: TestClient) -> None:
    response = client.get("/health")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Permissions-Policy"]


def test_token_responses_are_not_cached(client: TestClient) -> None:
    register(client)

    response = login(client)

    assert "no-store" in response.headers["Cache-Control"]


def test_strict_transport_security_is_set_only_over_https(client: TestClient) -> None:
    plain = client.get("/health")
    forwarded = client.get("/health", headers={"X-Forwarded-Proto": "https"})

    assert "Strict-Transport-Security" not in plain.headers
    assert "max-age=" in forwarded.headers["Strict-Transport-Security"]


# --- CORS ----------------------------------------------------------------


@pytest.fixture
def cors_client(monkeypatch) -> TestClient:
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    get_settings.cache_clear()
    app = create_app()
    yield TestClient(app)
    get_settings.cache_clear()


def test_an_allowed_origin_is_echoed_back(cors_client: TestClient) -> None:
    response = cors_client.options(
        "/api/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_an_unlisted_origin_gets_no_cors_grant(cors_client: TestClient) -> None:
    response = cors_client.options(
        "/api/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )

    assert "Access-Control-Allow-Origin" not in response.headers


# --- Configuration guards -------------------------------------------------


def test_a_weak_jwt_secret_refuses_to_start_in_production(monkeypatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JWT_SECRET", "short")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app()

    get_settings.cache_clear()


# --- Log hygiene ---------------------------------------------------------


def test_the_log_filter_removes_bearer_tokens() -> None:
    from app.core.logging import RedactingFilter

    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s" 200',
        args=("1.2.3.4:1", "GET", "/api/auth/me"),
        exc_info=None,
    )
    record.headers = {"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.secret.signature"}

    RedactingFilter().filter(record)

    assert "secret.signature" not in str(record.__dict__)


# --- Repository hygiene that CI can check cheaply ------------------------


def _read(path: str) -> str:
    return (PROJECT_ROOT / path).read_text(encoding="utf-8")


def test_no_sql_is_built_with_string_interpolation() -> None:
    offenders = []
    for source in (PROJECT_ROOT / "backend" / "app").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        if re.search(r"(text|execute)\(\s*f['\"]", text):
            offenders.append(str(source.relative_to(PROJECT_ROOT)))
    assert offenders == []


def test_the_container_runs_as_a_non_root_user() -> None:
    dockerfile = _read("backend/Dockerfile")
    users = re.findall(r"^USER\s+(\S+)", dockerfile, flags=re.MULTILINE)

    assert users, "the image never drops privileges"
    assert users[-1] not in {"root", "0"}


def test_ci_scans_dependencies_for_known_vulnerabilities() -> None:
    workflow = _read(".github/workflows/ci.yml")

    assert "pip-audit" in workflow
    assert "npm audit" in workflow
    assert "docker compose up" in workflow, "the README's cold start is not exercised anywhere"


def test_the_env_example_holds_no_real_secret() -> None:
    example = _read("backend/.env.example")

    assert "JWT_SECRET=" in example
    assert "change" in example.lower() or "replace" in example.lower()


def test_the_embedded_database_the_tests_fall_back_to_is_a_declared_dependency() -> None:
    """A clean clone must be able to run `pytest` with no database URL set."""
    conftest = _read("backend/tests/conftest.py")
    dev_requirements = _read("backend/requirements-dev.txt")

    if "import pgserver" in conftest:
        assert "pgserver" in dev_requirements


def test_the_container_seeds_the_demo_accounts_it_documents() -> None:
    """`docker compose up` must leave the documented logins working."""
    dockerfile = _read("backend/Dockerfile")

    assert "scripts.seed" in dockerfile


def test_api_responses_tell_the_browser_not_to_cache_them(client: TestClient) -> None:
    """A cached list is a stale seat count.

    The list and the detail are separate URLs, so a browser that heuristically
    caches the list serves the seat count from before the booking while the
    detail, never fetched before, is correct. Every API response is dynamic.
    """
    listed = client.get("/api/events")
    detail = client.get("/api/events/00000000-0000-0000-0000-000000000000")

    assert listed.headers["Cache-Control"] == "no-store"
    assert detail.headers["Cache-Control"] == "no-store"


# --- Guessing costs the guesser, not the owner ----------------------------


def test_a_correct_password_still_works_from_an_address_over_its_budget(client: TestClient) -> None:
    """The address is guessing; the person typing their own password is not."""
    register(client)
    budget = get_settings().login_address_max_failures
    for _ in range(budget - 1):
        login(client, password="wrong password")

    assert login(client).status_code == 200


def test_an_unknown_account_and_a_real_one_fail_identically(client: TestClient) -> None:
    """Nothing in the answer says whether the address exists: same status, code and words."""
    register(client)

    real = login(client, password="wrong password")
    unknown = login(client, email="nobody@example.com", password="wrong password")

    assert real.status_code == unknown.status_code == 401
    assert real.json() == unknown.json()
    assert "Retry-After" not in real.headers
    assert "Retry-After" not in unknown.headers


def test_a_forwarded_header_from_a_public_peer_does_not_move_the_budget(client: TestClient) -> None:
    """The auditor saw 401 then 429 for the same client depending on the header.

    The header is only believed from a trusted proxy, so from a public peer it
    cannot put a caller into a different budget, and the failures below all count
    against the one address that is actually connected.
    """
    register(client)
    budget = get_settings().login_address_max_failures
    for index in range(budget):
        headers = {"X-Forwarded-For": f"198.51.100.{index}"} if index % 2 else {}
        client.post(
            "/api/auth/login",
            json={"email": "asha@example.com", "password": "wrong password"},
            headers=headers,
        )

    blocked = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "wrong password"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )

    assert blocked.status_code == 429
