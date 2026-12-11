"""The two faults that took the live limiter out, reproduced here.

Both were found on the deployed host and neither showed up in this suite: the
tests ran against a session that stayed open and a peer that was not an edge, so
the budget looked healthy while the running app had none. Each test below
reproduces the live shape instead, and each one fails on the build that was
deployed.
"""

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.core import rate_limit, shared_limits
from app.core.db import get_session
from app.main import create_app
from app.models.password_reset import PasswordReset
from app.models.rate_limit_hit import RateLimitHit
from app.models.user import User
from tests.counter_survival import assert_the_count_survives

# Addresses from the live log. Six different ones appeared in one seven-second
# burst from one client, because they are Cloudflare's edge, not the caller.
EDGE = "172.71.124.208"
OTHER_EDGE = "104.22.66.105"
CALLER = "203.0.113.9"


@pytest.fixture
def live_client(engine):
    """A client whose session ends with each request, the way the deployed app's does.

    The shared `client` fixture hands every request one open session, so a row
    that was only flushed is still visible to the next request and a budget that
    never commits looks healthy. That is exactly the gap that hid this fault on
    the live host, so this fixture reproduces the real lifecycle instead.
    """
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    def _session():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app = create_app()
    app.dependency_overrides[get_session] = _session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_a_cloudflare_peer_keys_on_the_client_it_names() -> None:
    """The edge in front of the app is not the caller, and its header says who is."""
    assert rate_limit.is_edge_proxy(EDGE) is True
    assert rate_limit.is_edge_proxy(OTHER_EDGE) is True
    assert rate_limit.is_edge_proxy(CALLER) is False
    assert rate_limit.caller_key(EDGE, CALLER, named_by_edge=CALLER) == CALLER


def test_the_live_chain_render_in_front_of_cloudflare_keys_on_the_client() -> None:
    """What the deployed host actually sends: a private peer, then the edge, then the client."""
    assert rate_limit.caller_key("10.0.0.5", f"{CALLER}, {EDGE}", named_by_edge=CALLER) == CALLER


def test_a_stranger_cannot_name_itself_through_a_header() -> None:
    """A peer that is neither our proxy nor a published edge is metered as itself."""
    assert rate_limit.caller_key("198.51.100.7", CALLER, named_by_edge="1.1.1.1") == "198.51.100.7"


def test_the_deployed_shape_keys_on_the_client() -> None:
    """The exact request this host sees: a private peer, then the edge, then the client.

    The peer comes from the hosting agent's access log, and the chain from the
    reset log lines. The edge is one entry left of the peer, which is why "the
    nearest hop" has to mean the rightmost entry in the header and not the peer.
    """
    peer = "10.27.69.11"
    chain = "203.0.113.5, 172.71.124.208"
    assert rate_limit.caller_key(peer, chain, named_by_edge="203.0.113.5") == "203.0.113.5"
    # With no edge header at all the walk still reaches the client, one entry
    # past the edge.
    assert rate_limit.caller_key(peer, chain) == "203.0.113.5"


def test_a_public_peer_is_itself_and_never_the_header() -> None:
    """The spoofing case: not our proxy and not an edge, so nothing it wrote counts."""
    peer = "198.51.100.7"
    assert (
        rate_limit.caller_key(peer, "203.0.113.5, 172.71.124.208", named_by_edge="1.1.1.1") == peer
    )
    assert rate_limit.caller_key(peer, "203.0.113.5", named_by_edge="203.0.113.5") == peer


def test_a_metered_request_that_returns_early_still_spends_its_budget(live_client, engine) -> None:
    """The hit has to be committed, or the next request starts from zero.

    Read on a second connection: that sees only what was committed, which is all
    the next request will see.
    """
    response = live_client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})
    assert response.status_code == 202
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT count(*) FROM rate_limit_hits")).scalar_one()
    assert rows == 2, "one caller row and one address row, committed"


def test_the_fourth_reset_to_one_address_is_refused(live_client) -> None:
    """The per-address budget is three, and it is the one that bounds live links."""
    statuses = [
        live_client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"}).status_code
        for _ in range(4)
    ]
    assert statuses == [202, 202, 202, 429]


def test_a_store_failure_refuses_the_request_instead_of_allowing_it(live_client, monkeypatch) -> None:
    """A budget that cannot be counted is a budget that is not there.

    The moment the store is unavailable is the moment the guard is worth most, so
    the answer is a refusal, never the mail.
    """

    def broken(self, session, key):  # noqa: ANN001 - stands in for the store's own call
        raise RuntimeError("the database is not answering")

    # The store itself, not one budget: a locked table or a dropped connection
    # does not care which window was asking.
    monkeypatch.setattr(shared_limits.SharedSlidingWindow, "hit", broken)
    response = live_client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "rate_limit_unavailable"


def test_a_newer_link_makes_the_older_one_dead(db_session) -> None:
    """Asking twice leaves one working link, not two live for half an hour each."""
    from app.core.security import hash_password
    from app.services import password_reset_service

    db_session.add(
        User(email="asha@example.com", password_hash=hash_password("correct horse battery"))
    )
    db_session.commit()
    password_reset_service.request(db_session, email="asha@example.com")
    password_reset_service.request(db_session, email="asha@example.com")
    live = db_session.scalars(
        select(PasswordReset).where(PasswordReset.used_at.is_(None))
    ).all()
    total = db_session.scalar(select(func.count()).select_from(PasswordReset))
    assert len(live) == 1
    assert total == 2


# The four counter paths, all through the one helper. Each request below ends
# without committing anything of its own, which is the shape that hid the fault
# the first time: a 202 for an address with no account, a 401 for a wrong
# password, a 401 for a token that is not one, and a 409 for an address that
# already has an account.
def test_a_reset_count_survives_the_request_that_spent_it(live_client, engine) -> None:
    assert_the_count_survives(
        engine,
        lambda: live_client.post(
            "/api/auth/password-reset/request", json={"email": "nobody@example.com"}
        ),
        rows=2,
    )


def test_a_sign_in_failure_count_survives_the_401(live_client, engine) -> None:
    def wrong_password():
        answer = live_client.post(
            "/api/auth/login", json={"email": "nobody@example.com", "password": "not the password"}
        )
        assert answer.status_code == 401

    assert_the_count_survives(engine, wrong_password, rows=2)


def test_a_sign_up_count_survives_a_sign_up_that_creates_nothing(live_client, engine) -> None:
    """A second sign-up for a known address answers 201 and writes no account.

    That is the register path's early return: the counters are spent, the route
    changes nothing, and nothing on the path commits them.
    """
    body = {"email": "asha@example.com", "password": "correct horse battery"}
    live_client.post("/api/auth/register", json=body)
    with engine.connect() as connection:
        users_before = connection.execute(text("SELECT count(*) FROM users")).scalar_one()

    def again():
        assert live_client.post("/api/auth/register", json=body).status_code == 201

    assert_the_count_survives(engine, again, rows=2)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == users_before


def test_a_refresh_count_survives_the_401(live_client, engine) -> None:
    def bad_token():
        answer = live_client.post("/api/auth/refresh", json={"refresh_token": "not a token"})
        assert answer.status_code == 401

    assert_the_count_survives(engine, bad_token, rows=1)


def test_a_ticket_link_longer_than_the_column_is_still_metered(live_client, engine) -> None:
    """A path that carries a token is longer than the counter column allows.

    The public endpoints are metered per path, and a redeem link puts a token in
    the path, so the key is hundreds of characters. Storing it whole failed the
    insert and took the endpoint down with a 500 the moment the row was committed
    rather than flushed.
    """
    assert_the_count_survives(
        engine, lambda: live_client.get("/api/tickets/" + "a" * 400), rows=1
    )


def test_the_stored_key_is_exactly_one_prefix_and_the_value(db_session) -> None:
    """Read the key as text, not just as a value compared to itself.

    The window's name is the prefix. When the callers prefixed as well, the row
    read `reset:ip:reset:ip:64.70.115.161`: counting was unaffected, because the
    doubling was consistent, but the table looked like a bug and the next person
    to "fix" it in one place would have split one caller into two buckets.
    """
    assert shared_limits.reset_caller_window.hit(db_session, "64.70.115.161") == 0
    assert db_session.scalars(select(RateLimitHit.key)).all() == ["reset:ip:64.70.115.161"]


def test_a_value_too_long_for_the_column_is_stored_as_its_hash(db_session) -> None:
    """A redeem path carries a token, so the value is unbounded and the column is not."""
    value = "/api/tickets/" + "a" * 400 + ":203.0.113.9"
    assert shared_limits.public_window.hit(db_session, value) == 0
    key = db_session.scalars(select(RateLimitHit.key)).one()
    assert key == "public:sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()
    assert len(key) < 255
