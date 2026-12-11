"""Sliding-window budgets kept in the database, so every process shares one.

`rate_limit.py` counts in a dictionary. That is a budget per process, and a host
that runs two of them gives one caller two budgets in no predictable order: some
requests are refused and some are not, for the same caller, in the same minute.
These counters live in a table instead, and the check and the record happen under
one lock for the key, so two requests arriving together cannot both take the last
place in the window.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.rate_limit_hit import RateLimitHit


def _now() -> datetime:
    return datetime.now(timezone.utc)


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
        return f"{self.name}:{key}"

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
# One address, three messages in fifteen minutes, whoever asks for them.
#
# This is not only about mail volume. It is what bounds how many live reset links
# exist for one person at a time: three in a quarter of an hour, each good for
# thirty minutes. Do not remove it when mail is wired up on the grounds that the
# outbox is cheap; the thing being protected is the person's inbox and the number
# of working links in it.
reset_email_window = SharedSlidingWindow("reset:email", seconds=lambda: 900.0, limit=lambda: 3)
