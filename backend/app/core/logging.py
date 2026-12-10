"""Log setup that keeps credentials out of the log stream."""

import logging
import re

_TOKEN_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_HEADER_NAMES = {"authorization", "cookie", "set-cookie", "x-api-key"}


class RedactingFilter(logging.Filter):
    """Strip bearer tokens and credential headers from anything a log record carries."""

    def filter(self, record: logging.LogRecord) -> bool:
        headers = getattr(record, "headers", None)
        if isinstance(headers, dict):
            record.headers = {
                name: ("***" if name.lower() in _HEADER_NAMES else value)
                for name, value in headers.items()
            }
        if isinstance(record.msg, str):
            record.msg = _TOKEN_PATTERN.sub(r"\1***", record.msg)
        if record.args:
            record.args = tuple(
                _TOKEN_PATTERN.sub(r"\1***", arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


def install_log_redaction() -> None:
    """Attach the filter to the root logger and the access log once per process."""
    redacting = RedactingFilter()
    for name in ("", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if not any(isinstance(existing, RedactingFilter) for existing in logger.filters):
            logger.addFilter(redacting)
