"""Expire holds whose time is up and return their seats.

Run it from cron, a Kubernetes CronJob, or a loop in the container:

    python -m scripts.reap_holds

Every hold endpoint also expires the holds it can see before doing anything, so
the reaper is a backstop for holds nobody comes back to, not the only thing
keeping inventory honest.
"""

from app.core.db import get_session_factory
from app.services import hold_service


def main() -> None:
    session = get_session_factory()()
    try:
        expired = hold_service.reap_expired(session)
        print(f"expired {expired} hold(s)")
    finally:
        session.close()


if __name__ == "__main__":
    main()
