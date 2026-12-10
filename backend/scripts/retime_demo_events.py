"""Put the six demo events at the hour the fixture says, in their own zone.

Run once against a database that was seeded by an older build:

    python -m scripts.retime_demo_events

The demo seed is gated to development, which is right: a production process must
not rewrite rows at boot. That gate also means a database seeded before the demo
start time was fixed keeps the old times forever, because the seed never reaches
it. This command is the deliberate, one-off path for that database.

It touches the six demo event codes and nothing else, keeps every seat and every
booking, is safe to run twice, and rolls an event whose date has already passed
forward to the next slot rather than leaving it behind.
"""

import logging
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.core.db import get_session_factory
from app.models.event import Event

# The demo fixture: code and the number of days ahead the seed would place it.
DEMO_TIMEZONE = ZoneInfo("Asia/Kolkata")
DEMO_START_HOUR = 19
DEMO_START_MINUTE = 30
DEMO_EVENTS: tuple[tuple[str, int], ...] = (
    ("KATA-MUSIC-01", 3),
    ("KATA-CONF-01", 21),
    ("KATA-SPORT-01", 9),
    ("KATA-THEATRE-01", 14),
    ("KATA-MUSIC-02", 30),
    ("KATA-OTHER-01", 5),
)
DEMO_CODES = frozenset(code for code, _ in DEMO_EVENTS)


def target_start(now: datetime, days: int) -> datetime:
    """The evening slot ``days`` ahead, in the demo zone, as UTC."""
    local = now.astimezone(DEMO_TIMEZONE) + timedelta(days=days)
    start = local.replace(hour=DEMO_START_HOUR, minute=DEMO_START_MINUTE, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


def retime(session, now: datetime | None = None) -> dict[str, int]:
    """Move each demo event to its slot. Returns what happened, per event."""
    moment = now or datetime.now(timezone.utc)
    counts = {"retimed": 0, "unchanged": 0, "missing": 0}
    logger = logging.getLogger("app.retime")
    for code, days in DEMO_EVENTS:
        event = session.scalar(select(Event).where(Event.event_code == code))
        if event is None:
            counts["missing"] += 1
            logger.info("retime_skipped code=%s reason=not_found", code)
            continue
        if event.event_code not in DEMO_CODES:  # pragma: no cover - defensive
            continue
        wanted = target_start(moment, days)
        # An event whose slot has already gone by would be moved to a time in the
        # past, which is not a fixture: roll it forward to the next slot instead.
        if wanted <= moment:
            wanted = target_start(moment + timedelta(days=1), days)
        if event.starts_at == wanted:
            counts["unchanged"] += 1
            logger.info("retime_unchanged code=%s at=%s", code, wanted.isoformat())
            continue
        logger.info(
            "retime_event code=%s was=%s now=%s",
            code,
            event.starts_at.isoformat(),
            wanted.isoformat(),
        )
        event.starts_at = wanted
        counts["retimed"] += 1
    session.commit()
    return counts


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    with get_session_factory()() as session:
        counts = retime(session)
    print(
        "retime: retimed={retimed} unchanged={unchanged} missing={missing}".format(**counts)
    )
    if counts["retimed"] == 0:
        print("retime: nothing to change")
    return 0


if __name__ == "__main__":
    sys.exit(main())
