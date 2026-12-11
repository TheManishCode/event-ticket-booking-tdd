"""Refusing the passwords that are tried first, the ones already leaked, and the shapes.

The list is a file next to the code (`app/data/common_passwords.txt`, the 3000 most
common passwords from the SecLists `10k-most-common` list) rather than a constant, so
it ships with the image and can be replaced without a code change.

The comparison is against the whole password, case-insensitively. A substring rule
would refuse `correct horse battery` for containing `horse` and teach people to pick
something that only looks stronger; what matters is whether the password somebody
chose is one of the passwords everybody tries.
"""

import hashlib
import logging
import urllib.request
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings

_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "common_passwords.txt"

COMMON_PASSWORD_MESSAGE = (
    "That password is one of the most commonly used passwords, so it is refused. "
    "Pick a longer phrase you have not used anywhere else."
)
BREACHED_PASSWORD_MESSAGE = (
    "That password appears in a public breach of leaked passwords, so it is refused. "
    "Pick a phrase you have not used anywhere else."
)
PREDICTABLE_PASSWORD_MESSAGE = (
    "That password is a pattern: a short word repeated, a run of characters in order, "
    "or your own email address. Pick something a stranger would not guess from knowing you."
)

_HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/"


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    """The shipped list, lowercased. Read once; the file does not change at runtime."""
    with _DATA_FILE.open(encoding="utf-8") as handle:
        return frozenset(line.strip().casefold() for line in handle if line.strip())


def refuse_if_common(password: str) -> str:
    """Return the password when it is not on the list, else raise for the 422."""
    if password.casefold() in common_passwords():
        raise ValueError(COMMON_PASSWORD_MESSAGE)
    return password


def refuse_if_breached(password: str) -> str:
    """Refuse a password the breach corpus already knows, by hash prefix only.

    k-anonymity: the request carries the first five characters of the SHA-1 digest
    and the answer is the whole bucket of suffixes that share it, so the corpus
    never learns which password was checked. Fail-open, loudly: an outage at the
    other end must not stop every sign-up and every password change, so the
    request goes out, the log line records that the check could not be made, and
    the password is allowed through the one time nobody could check it.
    """
    settings = get_settings()
    if not settings.breach_check_enabled:
        return password
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()  # noqa: S324 - the API is SHA-1
    prefix, suffix = digest[:5], digest[5:]
    request = urllib.request.Request(  # noqa: S310 - a fixed https URL
        _HIBP_RANGE_URL + prefix, headers={"User-Agent": "kata-app"}
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.breach_check_timeout_seconds) as answer:
            body = answer.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - fail-open is the documented behaviour
        logging.getLogger("app.auth").warning("breach_check_unavailable")
        return password
    for line in body.splitlines():
        found, _, count = line.partition(":")
        if found.strip().upper() == suffix and (count.strip() or "0") != "0":
            raise ValueError(BREACHED_PASSWORD_MESSAGE)
    return password


def refuse_if_predictable(password: str, *, email: str | None = None) -> str:
    """Refuse the shapes a fifteen-character minimum is blind to.

    A long password is not automatically an unguessable one: `passwordpassword` is
    sixteen characters and worthless, `abcdefghijklmnop` is sixteen and worthless,
    and a password built from the account's own address is guessable by anyone who
    knows the address. These are structural checks, so they cost nothing and need
    no wordlist.
    """
    lowered = password.casefold()
    if _is_a_repeated_token(lowered):
        raise ValueError(PREDICTABLE_PASSWORD_MESSAGE)
    if _is_a_sequence(lowered):
        raise ValueError(PREDICTABLE_PASSWORD_MESSAGE)
    if email is not None and _contains_the_address(lowered, email.casefold()):
        raise ValueError(PREDICTABLE_PASSWORD_MESSAGE)
    return password


def _is_a_repeated_token(password: str) -> bool:
    """`passwordpassword`, `abcabcabc`, `123412341234`."""
    for size in range(1, len(password) // 2 + 1):
        if len(password) % size == 0 and password[:size] * (len(password) // size) == password:
            return True
    return False


def _is_a_sequence(password: str) -> bool:
    """`abcdefghijklmnop`, `9876543210987654`, `1234567890123456`.

    Digits wrap: 9 to 0 is the same run as 1 to 2, so a digit password is allowed
    the wrap when it is otherwise a single step in one direction.
    """
    if len(password) < 4:
        return False
    steps = {ord(b) - ord(a) for a, b in zip(password, password[1:], strict=False)}
    if steps in ({1}, {-1}):
        return True
    return password.isdigit() and steps in ({1, -9}, {-1, 9})


def _contains_the_address(password: str, email: str) -> bool:
    """`manishmanish1234` is not a password, it is the account's own name."""
    local_part = email.split("@")[0]
    return len(local_part) >= 3 and local_part in password
