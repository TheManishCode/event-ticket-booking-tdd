"""A small in-process sliding-window limiter for authentication attempts.

Single-process state is enough for one container and keeps the kata dependency
free. A deployment with more than one API process needs a shared store, which is
recorded in docs/improvements.md rather than half-built here.
"""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.config import get_settings


class SlidingWindowLimiter:
    """Count recent attempts per key and say how long a caller must wait."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _window(self) -> float:
        return float(get_settings().auth_attempt_window_seconds)

    def _limit(self) -> int:
        return get_settings().auth_max_attempts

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
