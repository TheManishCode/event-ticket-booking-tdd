"""A small in-process sliding-window limiter for authentication attempts.

Single-process state is enough for one container and keeps the kata dependency
free. A deployment with more than one API process needs a shared store, which is
recorded in docs/improvements.md rather than half-built here.
"""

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

# The public endpoints (/api/ask, /api/tickets/{token}) need no session, so the
# window is per caller address and per path: spending the ask budget must not
# spend the redeem budget.
public_limiter = SlidingWindowLimiter(
    window=lambda: float(get_settings().public_rate_limit_window_seconds),
    limit=lambda: get_settings().public_rate_limit_requests,
)


def public_rate_limit(request: Request) -> None:
    """Meter a public endpoint per caller address and per path.

    A dependency rather than middleware, so the routes that need no session say
    so at the route instead of in a global list that drifts.
    """
    client = request.client.host if request.client else "unknown"
    key = f"{request.url.path}:{client}"
    wait = public_limiter.retry_after(key)
    if wait:
        raise AppError(
            "rate_limited",
            "Too many requests from this address. Try again shortly.",
            429,
            headers={"Retry-After": str(wait)},
        )
    public_limiter.record_failure(key)
