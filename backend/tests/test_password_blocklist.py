"""The password rules: the shipped list, the breach check, and the shapes."""

import hashlib
from pathlib import Path

import pytest

from app.core import passwords


def test_the_list_ships_next_to_the_code() -> None:
    """A list the image does not carry is a list that refuses nothing."""
    path = Path(passwords.__file__).parent.parent / "data" / "common_passwords.txt"

    assert path.is_file()
    assert len(passwords.common_passwords()) == 3000


def test_a_listed_password_is_refused() -> None:
    with pytest.raises(ValueError) as refused:
        passwords.refuse_if_common("password")

    assert "commonly used" in str(refused.value)


def test_the_comparison_ignores_case() -> None:
    """Somebody typing Password is choosing the same password."""
    with pytest.raises(ValueError):
        passwords.refuse_if_common("PASSWORD")


def test_a_password_that_merely_contains_a_listed_word_is_allowed() -> None:
    """Whole-password comparison, not substring: a phrase is not made weaker by a word in it."""
    assert passwords.refuse_if_common("correct horse battery") == "correct horse battery"


def test_registration_refuses_a_listed_password_when_it_is_long_enough(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wiring, proven with a list entry long enough to reach the check.

    The shipped top-3000 list has no entry as long as the fifteen-character floor,
    so a request carrying one of its entries is refused for its length before this
    check is reached. This test swaps in a list that can reach the check, which is
    what proves the validator is wired to the request at all.
    """
    monkeypatch.setattr(
        passwords, "common_passwords", lambda: frozenset({"a very common password"})
    )
    response = client.post(
        "/api/auth/register",
        json={"email": "someone@example.com", "password": "a very common password"},
    )

    assert response.status_code == 422
    assert "commonly used" in response.text


def test_a_short_token_repeated_is_refused() -> None:
    """Sixteen characters, and worth nothing: a wordlist would never catch it."""
    for password in ("passwordpassword", "abcabcabcabcabc", "1234123412341234"):
        with pytest.raises(ValueError):
            passwords.refuse_if_predictable(password)


def test_a_run_of_characters_in_order_is_refused() -> None:
    for password in ("abcdefghijklmnop", "9876543210987654", "1234567890123456"):
        with pytest.raises(ValueError):
            passwords.refuse_if_predictable(password)


def test_a_password_built_from_the_account_address_is_refused() -> None:
    with pytest.raises(ValueError):
        passwords.refuse_if_predictable("manishmanish1234", email="manish@example.com")


def test_an_ordinary_phrase_is_still_allowed() -> None:
    assert passwords.refuse_if_predictable("correct horse battery", email="asha@example.com")


def test_registration_refuses_a_predictable_password(client) -> None:
    """The shape checks are wired to the request, not only to the module."""
    response = client.post(
        "/api/auth/register",
        json={"email": "asha@example.com", "password": "passwordpassword"},
    )

    assert response.status_code == 422
    assert "pattern" in response.text


def test_registration_refuses_a_password_made_of_the_account_address(client) -> None:
    response = client.post(
        "/api/auth/register",
        json={"email": "manish@example.com", "password": "manishmanish1234"},
    )

    assert response.status_code == 422


class _Answer:
    def __init__(self, body: str) -> None:
        self._body = body

    def __enter__(self) -> "_Answer":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body.encode()


@pytest.fixture
def breach_check_on(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("BREACH_CHECK_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_a_breached_password_is_refused_by_hash_prefix(monkeypatch, breach_check_on) -> None:
    password = "this-is-in-a-breach"
    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    body = f"0000000000000000000000000000000000A:3\r\n{digest[5:]}:42\r\n"
    monkeypatch.setattr(passwords.urllib.request, "urlopen", lambda request, timeout: _Answer(body))

    with pytest.raises(ValueError):
        passwords.refuse_if_breached(password)


def test_the_request_carries_only_the_first_five_characters(monkeypatch, breach_check_on) -> None:
    """k-anonymity: the corpus must not learn which password was checked."""
    seen: list[str] = []

    def _capture(request, timeout):
        seen.append(request.full_url)
        return _Answer("")

    password = "correct horse battery"
    monkeypatch.setattr(passwords.urllib.request, "urlopen", _capture)
    passwords.refuse_if_breached(password)

    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    assert seen == [f"https://api.pwnedpasswords.com/range/{digest[:5]}"]


def test_an_unreachable_corpus_lets_the_password_through_and_says_so(
    monkeypatch, breach_check_on, caplog
) -> None:
    """Fail-open, loudly: an outage must not stop every sign-up."""

    def _explode(request, timeout):
        raise OSError("no route to host")

    monkeypatch.setattr(passwords.urllib.request, "urlopen", _explode)

    assert passwords.refuse_if_breached("correct horse battery") == "correct horse battery"
    assert "breach_check_unavailable" in caplog.text


def test_the_check_can_be_turned_off_without_a_code_change(monkeypatch) -> None:
    called: list[str] = []
    monkeypatch.setattr(passwords.urllib.request, "urlopen", lambda *a, **k: called.append("x"))

    assert passwords.refuse_if_breached("correct horse battery") == "correct horse battery"
    assert called == []
