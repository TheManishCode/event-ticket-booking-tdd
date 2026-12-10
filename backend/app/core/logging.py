"""Log setup: one configuration, one shape, and no credentials in the stream.

An operator has to be able to tell a working system from a dead one from the log
alone, which means the things that matter each get a line: the process starting,
migrations applying, the seed declining, the reaper ticking, a hold expiring, a
booking created, an admission refused, and an unhandled exception with its route
and stack. Lines are `event` first and then `key=value` fields, so `grep
booking_created` finds every booking and `grep event_id=...` follows one event.
"""

import logging
import re

from app.core.config import get_settings

_TOKEN_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_HEADER_NAMES = {"authorization", "cookie", "set-cookie", "x-api-key"}


class RedactingFilter(logging.Filter):
    """Strip bearer tokens and credential headers from anything a log record carries."""

    def filter(self, record: logging.LogRecord) -> bool:
        headers = getattr(record, "headers", None)
        if isinstance(headers, dict):
            record.headers = {
                name: ("***" if name.lower() in _HEADER_NAMES else value) for name, value in headers.items()
            }
        if isinstance(record.msg, str):
            record.msg = _TOKEN_PATTERN.sub(r"\1***", record.msg)
        if record.args:
            record.args = tuple(
                _TOKEN_PATTERN.sub(r"\1***", arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


LOG_FORMAT = "%(asctime)s level=%(levelname)s logger=%(name)s %(message)s"


def configure_logging(level: str | None = None) -> None:
    """Set up the root logger once, with a level that can be changed from the environment."""
    resolved = (level or get_settings().resolved_log_level).upper()
    logging.basicConfig(level=resolved, format=LOG_FORMAT, datefmt="%Y-%m-%dT%H:%M:%S%z", force=True)
    install_log_redaction()


def install_log_redaction() -> None:
    """Attach the filter to the root logger and the access log once per process."""
    redacting = RedactingFilter()
    for name in ("", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if not any(isinstance(existing, RedactingFilter) for existing in logger.filters):
            logger.addFilter(redacting)
