"""A small in-process scheduler that returns the seats of holds that have run out.

Every read already reaps, so this is the backstop for a store nobody is looking
at: an abandoned checkout on an event nobody visits still goes back on sale.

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
from app.services import hold_service

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]


class HoldReaper:
    """Run one reap now, or run it every `interval_seconds` on a daemon thread."""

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
        """Expire every hold whose time is up. Idempotent, so overlap is harmless."""
        session = self._session_factory()
        try:
            return hold_service.reap_expired(session)
        except Exception:  # noqa: BLE001 - a backstop must not take the app down
            logger.exception("hold reaper pass failed")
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
