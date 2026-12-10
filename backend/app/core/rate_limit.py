"""A small in-process sliding-window limiter for authentication attempts.

Single-process state is enough for one container and keeps the kata dependency
free. A deployment with more than one API process needs a shared store, which is
recorded in docs/improvements.md rather than half-built here.
"""

import ipaddress
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError


class SlidingWindowLimiter:
    """Count recent attempts per key and say how long a caller must wait."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        window: Callable[[], float] | None = None,
        limit: Callable[[], int] | None = None,
    ) -> None:
        self._clock = clock
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._window_setting = window or (lambda: float(get_settings().auth_attempt_window_seconds))
        self._limit_setting = limit or (lambda: get_settings().auth_max_attempts)

    def _window(self) -> float:
        return self._window_setting()

    def _limit(self) -> int:
        return self._limit_setting()

    def retry_after(self, key: str) -> int:
        """Seconds the caller must wait, or 0 when the key may try now."""
        now = self._clock()
        window = self._window()
        with self._lock:
            attempts = self._attempts.get(key)
            if not attempts:
                return 0
            while attempts and now - attempts[0] > window:
                attempts.popleft()
            if len(attempts) < self._limit():
                return 0
            return max(1, int(window - (now - attempts[0])) + 1)

    def record_failure(self, key: str) -> None:
        """Count one failed attempt against the key."""
        now = self._clock()
        with self._lock:
            self._attempts[key].append(now)

    def clear(self, key: str) -> None:
        """Forget a key's history, used after a successful sign-in."""
        with self._lock:
            self._attempts.pop(key, None)

    def reset(self) -> None:
        """Drop every key. Tests use this; nothing in the app calls it."""
        with self._lock:
            self._attempts.clear()


login_limiter = SlidingWindowLimiter()


class ProgressiveBackoff:
    """Slow repeated failures down instead of locking anybody out.

    The key is whatever was typed, never whether an account exists, so a wrong
    password for a real account and a wrong password for an unknown one cost the
    same and answer the same. Nothing here refuses a correct password: the delay
    is a cost on guessing, not a lock on the owner.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        after: Callable[[], int] | None = None,
        step: Callable[[], float] | None = None,
        cap: Callable[[], float] | None = None,
        window: Callable[[], float] | None = None,
    ) -> None:
        self._clock = clock
        self._after = after or (lambda: get_settings().login_backoff_after)
        self._step = step or (lambda: get_settings().login_backoff_step_seconds)
        self._cap = cap or (lambda: get_settings().login_backoff_max_seconds)
        self._window = window or (lambda: float(get_settings().login_address_window_seconds))
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        now = self._clock()
        window = self._window()
        attempts = self._failures[key]
        while attempts and now - attempts[0] > window:
            attempts.popleft()
        return attempts

    def record_failure(self, key: str) -> float:
        """Count one failure and return how long this caller should be made to wait."""
        with self._lock:
            attempts = self._recent(key)
            attempts.append(self._clock())
            over = len(attempts) - self._after()
            if over <= 0:
                return 0.0
            return min(self._step() * (2 ** (over - 1)), self._cap())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def failures(self, key: str) -> int:
        with self._lock:
            return len(self._recent(key))

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


# Failures per address, so an address that is clearly guessing is answered 429
# rather than being allowed to guess forever. Deliberately generous: a campus or
# office NAT can hold dozens of people typing their own passwords.
address_failures = SlidingWindowLimiter(
    window=lambda: float(get_settings().login_address_window_seconds),
    limit=lambda: get_settings().login_address_max_failures,
)

account_backoff = ProgressiveBackoff()

# The public endpoints (/api/ask, /api/tickets/{token}) need no session, so the
# window is per caller address and per path: spending the ask budget must not
# spend the redeem budget.
public_limiter = SlidingWindowLimiter(
    window=lambda: float(get_settings().public_rate_limit_window_seconds),
    limit=lambda: get_settings().public_rate_limit_requests,
)


# Booking, cancelling and holding write rows, so they are metered per caller as
# well as per account: a script cannot spin the seat counter.
booking_limiter = SlidingWindowLimiter(
    window=lambda: float(get_settings().booking_rate_limit_window_seconds),
    limit=lambda: get_settings().booking_rate_limit_requests,
)


def _trusted_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for chunk in get_settings().trusted_proxies.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            networks.append(ipaddress.ip_network(chunk, strict=False))
        except ValueError:
            continue
    return networks


def is_trusted_proxy(host: str) -> bool:
    """Is this peer a proxy whose forwarded header we should believe?"""
    try:
        address = ipaddress.ip_address(host.strip())
    except ValueError:
        return False
    return any(address.version == network.version and address in network for network in _trusted_networks())


def caller_key(
    peer: str,
    forwarded_for: str | None,
    *,
    trusted: Callable[[str], bool] | None = None,
) -> str:
    """The address a request is metered against.

    Behind a proxy every request shares one socket peer, so metering the peer
    would put every visitor in a single bucket. When the peer is a trusted
    proxy, the last hop of X-Forwarded-For is the address that proxy saw, and
    it is the one to use: earlier hops are whatever the client chose to send,
    so a forged value cannot move a caller into someone else's budget, and a
    caller with no header at all simply keeps the peer's bucket.
    """
    decide = trusted or is_trusted_proxy
    if not decide(peer):
        return peer
    hops = [hop.strip() for hop in (forwarded_for or "").split(",") if hop.strip()]
    return hops[-1] if hops else peer


def caller_address(request: Request) -> str:
    """The caller address for a request, honouring a trusted proxy in front."""
    peer = request.client.host if request.client else "unknown"
    return caller_key(peer, request.headers.get("x-forwarded-for"))


def public_rate_limit(request: Request) -> None:
    """Meter a public endpoint per caller address and per path.

    A dependency rather than middleware, so the routes that need no session say
    so at the route instead of in a global list that drifts.
    """
    key = f"{request.url.path}:{caller_address(request)}"
    wait = public_limiter.retry_after(key)
    if wait:
        raise AppError(
            "rate_limited",
            "Too many requests from this address. Try again shortly.",
            429,
            headers={"Retry-After": str(wait)},
        )
    public_limiter.record_failure(key)


def booking_rate_limit(request: Request) -> None:
    """Meter the ticket write endpoints per caller address and per path."""
    key = f"{request.url.path}:{caller_address(request)}"
    wait = booking_limiter.retry_after(key)
    if wait:
        raise AppError(
            "rate_limited",
            "Too many booking attempts from this address. Try again shortly.",
            429,
            headers={"Retry-After": str(wait)},
        )
    booking_limiter.record_failure(key)
