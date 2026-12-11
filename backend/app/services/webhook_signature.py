"""Signing a webhook body, and checking one that arrives.

A webhook is an unauthenticated POST from the open internet, so the signature is
the only thing that says the provider sent it. It is computed over the exact
bytes that arrived, never over a re-serialised object: an encoder that reorders a
key would break every honest signature and would also let a forged body through
whenever the two serialisations happened to agree.

The scheme is the one Stripe uses, because it is the one people recognise:
`t=<unix seconds>,v1=<hex hmac>` over `"<t>.<body>"`. The timestamp is inside the
signed string and is checked against a tolerance, so a captured request cannot be
replayed a week later.
"""

import hashlib
import hmac
import time

# Five minutes: long enough for a provider's own retry to arrive, short enough
# that a captured request is useless by the time anyone could reuse it.
TOLERANCE_SECONDS = 300


def sign(secret: str, body: bytes, *, timestamp: int | None = None) -> str:
    """The header value a provider would send for this body."""
    stamp = int(time.time() if timestamp is None else timestamp)
    digest = hmac.new(secret.encode("utf-8"), b"%d." % stamp + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def verify(
    secret: str,
    header: str,
    body: bytes,
    *,
    now: float | None = None,
    tolerance: int = TOLERANCE_SECONDS,
) -> bool:
    """True when this header signs this body with this secret, recently enough.

    A missing secret, a missing header and a malformed header are all "no": there
    is no case where an unverifiable webhook should be treated as verified.
    """
    if not secret or not header:
        return False
    stamp: int | None = None
    offered: list[str] = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            try:
                stamp = int(value)
            except ValueError:
                return False
        elif key == "v1":
            offered.append(value)
    if stamp is None or not offered:
        return False
    current = time.time() if now is None else now
    if abs(current - stamp) > tolerance:
        return False
    expected = hmac.new(secret.encode("utf-8"), b"%d." % stamp + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, candidate) for candidate in offered)
