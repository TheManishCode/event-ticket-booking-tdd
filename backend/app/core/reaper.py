"""A small in-process scheduler with two passes, for two different reasons.

Holds: every read already reaps, so this is the backstop for a store nobody is
looking at. An abandoned checkout on an event nobody visits still goes back on
sale.

Reset rows: nothing on any read path touches them, so this is their only home on
a host where traffic stops. Minting purges too, which keeps a busy table flat,
but the row left by the last request for an address would otherwise sit for ever.

Why in-process rather than a worker or a cron job: this host charges for anything
that is not a web service, and a paid worker for a backstop the read path already
covers is not worth the money. Several instances would each run their own reaper,
which is safe because every transition it makes is conditional on the hold still
being held; if that ever becomes wasteful, one shared cron replaces N threads
without changing anything else.
"""

import logging
import threading
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.db import get_session_factory
from app.services import hold_service, password_reset_service

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]


class Reaper:
    """Run one sweep now, or run it every `interval_seconds` on a daemon thread."""

    def __init__(
        self,
        *,
        interval_seconds: float,
        session_factory: SessionFactory | None = None,
    ) -> None:
        self.interval_seconds = interval_seconds
        self._session_factory = session_factory or get_session_factory()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> int:
        """Run both passes. Idempotent, so overlap is harmless.

        One session per pass, because a failure in one must not leave the other
        with a broken transaction to work in. Returns the holds returned to sale,
        which is what the caller logs; the purge reports itself when it removes
        anything.
        """
        returned = self._pass("hold", hold_service.reap_expired)
        purged = self._pass("reset", password_reset_service.purge_expired)
        if purged:
            logger.info("reaper_pass purged_reset_rows=%s", purged)
        return returned

    def _pass(self, name: str, work: Callable[[Session], int]) -> int:
        session = self._session_factory()
        try:
            return work(session)
        except Exception:  # noqa: BLE001 - a backstop must not take the app down
            logger.exception("%s reaper pass failed", name)
            return 0
        finally:
            session.close()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            expired = self.run_once()
            if expired:
                logger.info("reaper_pass expired=%s", expired)

    def start(self) -> None:
        if self._thread is not None:
            return
        logger.info("reaper_started interval_seconds=%s", self.interval_seconds)
        self._thread = threading.Thread(target=self._loop, name="hold-reaper", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
