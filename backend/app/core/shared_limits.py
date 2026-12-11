"""Sliding-window budgets kept in the database, so every process shares one.

`rate_limit.py` counts in a dictionary. That is a budget per process, and a host
that runs two of them gives one caller two budgets in no predictable order: some
requests are refused and some are not, for the same caller, in the same minute.
These counters live in a table instead, and the check and the record happen under
one lock for the key, so two requests arriving together cannot both take the last
place in the window.

The table is a sliding window and not a history: each hit prunes the rows older
than its own window, so it cannot answer "how many requests in total". That is
the right shape for a limiter and it is why nothing should be built on it that
wants a count over time.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.rate_limit_hit import RateLimitHit


def _now() -> datetime:
    return datetime.now(timezone.utc)


# The counter table's key column is a varchar(255), and the value part can come
# from a request path, where a redeem link carries a token. A key is stored as
# `name:value` when that fits and as `name:sha256:<digest>` when it does not, so
# the common case stays readable in the table and an unbounded input cannot
# overflow the column. The name carries the prefix; nothing else adds one.
KEY_LIMIT = 240


def _stored_key(name: str, key: str) -> str:
    stored = f"{name}:{key}"
    if len(stored) <= KEY_LIMIT:
        return stored
    return f"{name}:sha256:{sha256(key.encode('utf-8')).hexdigest()}"


class SharedSlidingWindow:
    """A budget of `limit` requests per `seconds`, counted where every process sees it."""

    def __init__(
        self,
        name: str,
        *,
        seconds: Callable[[], float],
        limit: Callable[[], int],
    ) -> None:
        self.name = name
        self._seconds = seconds
        self._limit = limit

    def _lock_key(self, key: str) -> str:
        return _stored_key(self.name, key)

    def spent(self, session: Session, key: str) -> int:
        """How many requests this key has spent in the window, for the log line."""
        since = _now() - timedelta(seconds=float(self._seconds()))
        return int(
            session.execute(
                select(func.count())
                .select_from(RateLimitHit)
                .where(RateLimitHit.key == self._lock_key(key), RateLimitHit.hit_at >= since)
            ).scalar_one()
        )

    def hit(self, session: Session, key: str) -> int:
        """Spend one request against this key; return 0 when allowed, else seconds to wait.

        The row is committed here, in this session but its own transaction,
        before the caller does any work. Flushing it is not enough and looks
        identical in a test: the request session is closed without a commit on
        every path that answers without writing anything else, which rolls the
        count back, so the next request reads zero and the budget is never spent.
        That is what a live host showed: thirty-seven metered requests, an empty
        table, and `spent=1` on every line.

        The lock is per key and taken in this transaction, so the count this
        request reads is the count the next one sees, and the lock is released by
        the commit that makes the row visible. Committing here also commits
        anything else the caller had pending in this session, which is why the
        guard is called before the route writes anything.
        """
        locked = self._lock_key(key)
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:locked))"), {"locked": locked})

        seconds = float(self._seconds())
        since = _now() - timedelta(seconds=seconds)
        session.execute(delete(RateLimitHit).where(RateLimitHit.key == locked, RateLimitHit.hit_at < since))
        spent = session.execute(
            select(RateLimitHit.hit_at).where(RateLimitHit.key == locked).order_by(RateLimitHit.hit_at)
        ).scalars().all()

        if len(spent) >= int(self._limit()):
            oldest = spent[0]
            return max(1, int(seconds - (_now() - oldest).total_seconds()) + 1)

        session.add(RateLimitHit(key=locked, hit_at=_now()))
        session.commit()
        return 0


class SharedFailureCount:
    """A count of failures per key inside a window, kept where every process sees it.

    A count in one process is a count per process: two workers see half the
    failures each, so the delay and the refusal they compute are each half of
    what one process would have decided. Same table, same lock as the budgets.
    """

    def __init__(
        self, name: str, *, seconds: Callable[[], float], limit: Callable[[], int] | None = None
    ) -> None:
        self.name = name
        self._seconds = seconds
        self._limit = limit

    def _lock_key(self, key: str) -> str:
        return _stored_key(self.name, key)

    def _count(self, session: Session, key: str) -> int:
        since = _now() - timedelta(seconds=float(self._seconds()))
        return int(
            session.execute(
                select(func.count())
                .select_from(RateLimitHit)
                .where(RateLimitHit.key == self._lock_key(key), RateLimitHit.hit_at >= since)
            ).scalar_one()
        )

    def failures(self, session: Session, key: str) -> int:
        return self._count(session, key)

    def record(self, session: Session, key: str) -> int:
        """Record one failure and return how many the key has inside the window.

        Committed here, in this session but its own transaction, for the same
        reason `SharedSlidingWindow.hit` commits: a failed sign-in answers 401 by
        raising, nothing commits on that path, and a flushed row is rolled back
        when the session closes. The count would then read zero for ever, the
        delay would never grow past its first step and the address budget would
        never refuse. The lock is released by this commit, which is what makes the
        failure visible to the next attempt.
        """
        locked = self._lock_key(key)
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:locked))"), {"locked": locked})
        since = _now() - timedelta(seconds=float(self._seconds()))
        session.execute(delete(RateLimitHit).where(RateLimitHit.key == locked, RateLimitHit.hit_at < since))
        session.add(RateLimitHit(key=locked, hit_at=_now()))
        session.commit()
        return self._count(session, key)

    def retry_after(self, session: Session, key: str) -> int:
        """Seconds to wait when this key has spent its budget, else 0."""
        if self._limit is None:
            return 0
        seconds = float(self._seconds())
        since = _now() - timedelta(seconds=seconds)
        spent = session.execute(
            select(RateLimitHit.hit_at)
            .where(RateLimitHit.key == self._lock_key(key), RateLimitHit.hit_at >= since)
            .order_by(RateLimitHit.hit_at)
        ).scalars().all()
        if len(spent) < int(self._limit()):
            return 0
        return max(1, int(seconds - (_now() - spent[0]).total_seconds()) + 1)

    def clear(self, session: Session, key: str) -> None:
        """Forget a key's failures, used after a successful sign-in.

        Committed too: the sign-in that clears them may answer without writing
        anything else, and a clear that is rolled back leaves the next failure
        reading a count that should have gone.
        """
        session.execute(delete(RateLimitHit).where(RateLimitHit.key == self._lock_key(key)))
        session.commit()


# One caller, ten reset requests in five minutes, however many processes answer.
reset_caller_window = SharedSlidingWindow(
    "reset:ip",
    seconds=lambda: float(get_settings().auth_attempt_window_seconds),
    limit=lambda: get_settings().auth_max_attempts,
)
# One shared budget for requests whose caller cannot be told apart: generous,
# because it is shared, and finite, because a request nobody can attribute must
# not be the one that gets a free pass.
reset_unattributed_window = SharedSlidingWindow(
    "reset:unattributed",
    seconds=lambda: float(get_settings().auth_attempt_window_seconds),
    limit=lambda: get_settings().auth_max_attempts * get_settings().unattributed_limit_multiple,
)
# One caller, ten sign-ups in five minutes.
auth_caller_window = SharedSlidingWindow(
    "auth:ip",
    seconds=lambda: float(get_settings().auth_attempt_window_seconds),
    limit=lambda: get_settings().auth_max_attempts,
)
# Refresh has its own budget and a much higher ceiling, because it protects
# against a different thing. A sign-up is an account that should not exist; a
# refresh is something a normal browser does on its own schedule and cannot
# choose to slow down. Sharing one counter would let an eagerly refreshing client
# stop people from signing up, and nobody would ever connect the two.
# 120 in five minutes is one refresh every 2.5 seconds sustained: far above any
# browser's own cadence (the access token lives 15 minutes, and twenty tabs
# refreshing at once is a burst of twenty inside the window), and low enough that
# a loop is stopped in seconds instead of running free.
refresh_caller_window = SharedSlidingWindow(
    "refresh:ip",
    seconds=lambda: float(get_settings().auth_attempt_window_seconds),
    limit=lambda: 120,
)
# One address, one notice an hour. This is not a request budget and it must never
# become one: a per-address refusal is an oracle that says whether the address has
# an account here. It gates the mail that tells the owner somebody tried, so a
# spray from many callers cannot fill their inbox.
register_address_window = SharedSlidingWindow("register:email", seconds=lambda: 3600.0, limit=lambda: 1)
# One caller, thirty booking writes a minute, and thirty public calls a minute.
booking_window = SharedSlidingWindow(
    "booking",
    seconds=lambda: float(get_settings().booking_rate_limit_window_seconds),
    limit=lambda: get_settings().booking_rate_limit_requests,
)
public_window = SharedSlidingWindow(
    "public",
    seconds=lambda: float(get_settings().public_rate_limit_window_seconds),
    limit=lambda: get_settings().public_rate_limit_requests,
)
# Failures per address, so an address that is clearly guessing is answered 429.
login_address_failures = SharedFailureCount(
    "login:ip",
    seconds=lambda: float(get_settings().login_address_window_seconds),
    limit=lambda: get_settings().login_address_max_failures,
)
# Failures per address typed, which is what the progressive delay is computed from.
# Consecutive failures on one account, with a window long enough that a slow guesser
# cannot wait it out. NIST SP 800-63B caps consecutive failures at 100; the count is
# per account, so a distributed attempt from many callers still adds up.
login_consecutive_failures = SharedFailureCount(
    "login:account-consecutive", seconds=lambda: 30 * 24 * 3600.0
)
login_account_failures = SharedFailureCount(
    "login:email", seconds=lambda: float(get_settings().login_address_window_seconds)
)
# Ten wrong codes kill one second-factor receipt. The receipt lives five minutes,
# so the window is the receipt's own life: once it is spent, every attempt with
# that receipt is refused until it expires anyway, and the receipt the person
# gets from signing in again is a different key and works. Without this, one
# receipt survives unlimited wrong guesses at three seconds each, which is about
# twenty-nine thousand a day against a six-digit code.
mfa_receipt_failures = SharedFailureCount("mfa:receipt", seconds=lambda: 300.0, limit=lambda: 10)
# One address, three messages in fifteen minutes, whoever asks for them.
#
# This is not only about mail volume. It is what bounds how many live reset links
# exist for one person at a time: three in a quarter of an hour, each good for
# thirty minutes. Do not remove it when mail is wired up on the grounds that the
# outbox is cheap; the thing being protected is the person's inbox and the number
# of working links in it.
reset_email_window = SharedSlidingWindow("reset:email", seconds=lambda: 900.0, limit=lambda: 3)
