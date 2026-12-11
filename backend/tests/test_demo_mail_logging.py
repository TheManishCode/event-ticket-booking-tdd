"""The demo switch: the link can leave the app, and only where that is the point."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app
from app.services import mail

PASSWORD = "correct horse battery"


@pytest.fixture
def demo_bodies(monkeypatch):
    """Turn the switch on for one test, as a demo host would in its environment."""
    monkeypatch.setattr(get_settings(), "demo_only_log_mail_bodies", True)


def test_by_default_the_body_is_not_logged(caplog, client: TestClient) -> None:
    caplog.set_level(logging.INFO, logger="app.mail")
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    caplog.clear()

    client.post("/api/auth/password-reset/request", json={"email": "asha@example.com"})

    assert "mail_sent to=asha@example.com" in caplog.text
    assert "token=" not in caplog.text


def test_with_the_switch_on_the_link_is_readable_in_the_log(demo_bodies, caplog, client: TestClient) -> None:
    caplog.set_level(logging.INFO, logger="app.mail")
    client.post("/api/auth/register", json={"email": "asha@example.com", "password": PASSWORD})
    caplog.clear()

    client.post("/api/auth/password-reset/request", json={"email": "asha@example.com"})

    assert "mail_sent_demo_body" in caplog.text
    assert "token=" in caplog.text
    # Loud on purpose: this line is a warning, not a note.
    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_production_refuses_to_start_with_the_switch_on(demo_bodies, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", "x" * 64)
    monkeypatch.setattr(settings, "ticket_link_key", "a-real-key")

    with pytest.raises(RuntimeError) as raised:
        settings.assert_startable()

    assert "DEMO_ONLY_LOG_MAIL_BODIES" in str(raised.value)


class _Collector(logging.Handler):
    """Collect what a logger emits. caplog cannot be used here: configure_logging
    reconfigures the root logger with force=True, which removes its handler."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[tuple[int, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append((record.levelno, record.getMessage()))


def test_the_startup_line_says_what_is_on(demo_bodies) -> None:
    collector = _Collector()
    logger = logging.getLogger("app")
    logger.addHandler(collector)
    try:
        create_app()
    finally:
        logger.removeHandler(collector)

    warnings = [line for level, line in collector.messages if level == logging.WARNING]
    assert any("DEMO_ONLY_LOG_MAIL_BODIES is on" in line for line in warnings)
    assert any("reset any account" in line for line in warnings)


def test_the_switch_is_off_unless_it_is_set() -> None:
    assert get_settings().demo_only_log_mail_bodies is False


def test_the_recording_mailer_is_untouched_by_the_switch(demo_bodies) -> None:
    recorder = mail.RecordingMailer()
    mail.set_mailer(recorder)
    try:
        mail.get_mailer().send(mail.OutboundMessage(to="a@example.com", subject="s", body="b"))
        assert [message.body for message in recorder.sent] == ["b"]
    finally:
        mail.set_mailer(mail.LoggingMailer())
