"""Outbound mail, behind a seam.

No provider is configured, deliberately: sending real mail needs an account in
the owner's name, and that is his decision, exactly like the payment gateway. The
default backend writes one line per message to the log, so the flow is visible in
development and provable in the test suite, and a real provider is a small
adapter behind the same interface rather than a change to the callers.
"""

import logging
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class OutboundMessage:
    to: str
    subject: str
    body: str


class Mailer(Protocol):
    def send(self, message: OutboundMessage) -> None: ...


class LoggingMailer:
    """Records that a message would have gone out, without its body.

    A log is not a mailbox: the subject and the recipient are enough to see the
    flow, and the body of a message to a person does not belong in a log file.
    """

    def send(self, message: OutboundMessage) -> None:
        logging.getLogger("app.mail").info(
            "mail_sent to=%s subject=%s", message.to, message.subject
        )


class RecordingMailer:
    """Keeps the messages in memory. Tests use it; nothing in the app does."""

    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []

    def send(self, message: OutboundMessage) -> None:
        self.sent.append(message)


_mailer: Mailer = LoggingMailer()


def get_mailer() -> Mailer:
    return _mailer


def set_mailer(mailer: Mailer) -> None:
    """Replace the backend, for tests or for a real provider once there is one."""
    global _mailer
    _mailer = mailer
