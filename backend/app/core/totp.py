"""Time-based one-time passwords, RFC 6238, in the standard library.

No new dependency: the whole algorithm is a HMAC over a counter, and a password
library that also owns hashing would be a second source of truth sitting next to
Argon2. What this file does not do is decide policy: the window, the replay check
and the throttling belong to the service that calls it.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

DIGITS = 6
PERIOD = 30

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def generate_secret(byte_length: int = 20) -> str:
    """A fresh base32 secret. Twenty bytes is what every authenticator app expects."""
    return base64.b32encode(secrets.token_bytes(byte_length)).decode("ascii").rstrip("=")


def _decode(secret: str) -> bytes:
    cleaned = secret.strip().upper().replace(" ", "")
    padding = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding, casefold=True)


def counter_at(moment: float | None = None) -> int:
    """Which thirty-second step a moment falls in."""
    return int((time.time() if moment is None else moment) // PERIOD)


def code_for(secret: str, counter: int) -> str:
    """The code for one step. Tests use this; the app only ever verifies."""
    digest = hmac.new(_decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def matching_counter(secret: str, code: str, *, at: float | None = None, window: int = 1) -> int | None:
    """The step a code belongs to, or None when it is not a code for this secret.

    The window covers the step either side of now, because a phone's clock drifts
    and a code typed just before a boundary is still the right code. The compare
    is constant time: a six-digit code is small enough to guess byte by byte if
    the comparison leaks where it stopped.
    """
    cleaned = code.strip().replace(" ", "")
    if len(cleaned) != DIGITS or not cleaned.isdigit():
        return None
    current = counter_at(at)
    for offset in range(-window, window + 1):
        candidate = current + offset
        if candidate < 0:
            continue
        if hmac.compare_digest(code_for(secret, candidate), cleaned):
            return candidate
    return None


def provisioning_uri(secret: str, *, account: str, issuer: str) -> str:
    """The otpauth:// link an authenticator app reads out of a QR code."""
    label = quote(f"{issuer}:{account}")
    query = urlencode(
        {
            "secret": secret,
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": PERIOD,
        }
    )
    return f"otpauth://totp/{label}?{query}"
