"""Expire holds whose time is up and return their seats.

Run it from cron, a Kubernetes CronJob, or a loop in the container:

    python -m scripts.reap_holds            # once
    python -m scripts.reap_holds --interval 30   # forever, every 30 seconds

Every hold endpoint also expires the holds it can see before doing anything, so
the reaper is a backstop for holds nobody comes back to, not the only thing
keeping inventory honest.
"""

import argparse
import time

from app.core.db import get_session_factory
from app.services import hold_service


def reap_once() -> int:
    session = get_session_factory()()
    try:
        return hold_service.reap_expired(session)
    finally:
        session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Return the seats of holds that have run out.")
    parser.add_argument("--interval", type=int, default=0, help="seconds between passes; 0 runs once")
    args = parser.parse_args()
    if args.interval <= 0:
        print(f"expired {reap_once()} hold(s)")
        return
    while True:
        print(f"expired {reap_once()} hold(s)", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
