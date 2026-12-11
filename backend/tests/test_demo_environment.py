"""The demo environment value: production's guards, plus the mail-log switch.

Demo exists because a demonstration host needs the reset link readable in the log
and nothing else that development relaxes. Every guard that used to read "is
production" has to read "is production or demo"; these tests check each one.
"""

import logging

import pytest

from app.core.config import get_settings
from app.main import create_app

SECRET = "x" * 64
KEY = "a-real-key"


def _settings(monkeypatch, environment: str, *, switch: bool = False):
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", environment)
    monkeypatch.setattr(settings, "jwt_secret", SECRET)
    monkeypatch.setattr(settings, "ticket_link_key", KEY)
    monkeypatch.setattr(settings, "demo_only_log_mail_bodies", switch)
    return settings


def test_demo_refuses_to_start_without_the_secrets(monkeypatch) -> None:
    settings = _settings(monkeypatch, "demo")
    monkeypatch.setattr(settings, "jwt_secret", "change-me-in-env")
    with pytest.raises(RuntimeError) as raised:
        settings.assert_startable()
    assert "JWT_SECRET" in str(raised.value)

    monkeypatch.setattr(settings, "jwt_secret", SECRET)
    monkeypatch.setattr(settings, "ticket_link_key", "")
    with pytest.raises(RuntimeError) as raised:
        settings.assert_startable()
    assert "TICKET_LINK_KEY" in str(raised.value)


def test_demo_keeps_the_production_guards(monkeypatch) -> None:
    settings = _settings(monkeypatch, "demo")
    settings.assert_startable()
    assert settings.docs_enabled is False
    assert settings.resolved_log_level == "INFO"
    assert settings.refresh_cookie_secure_effective is True

    app = create_app()
    assert app.docs_url is None
    assert app.openapi_url is None


class _Collector(logging.Handler):
    """configure_logging replaces the root handlers, so collect our own records."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_demo_with_the_switch_on_starts_and_warns(monkeypatch) -> None:
    _settings(monkeypatch, "demo", switch=True)
    collector = _Collector()
    logger = logging.getLogger("app")
    logger.addHandler(collector)
    try:
        create_app()
    finally:
        logger.removeHandler(collector)

    assert any("DEMO_ONLY_LOG_MAIL_BODIES is on" in record.getMessage() for record in collector.records)
    assert any(record.levelno == logging.WARNING for record in collector.records)


def test_production_still_refuses_the_switch(monkeypatch) -> None:
    settings = _settings(monkeypatch, "production", switch=True)
    with pytest.raises(RuntimeError) as raised:
        settings.assert_startable()
    assert "DEMO_ONLY_LOG_MAIL_BODIES" in str(raised.value)


def test_development_keeps_its_relaxations(monkeypatch) -> None:
    settings = _settings(monkeypatch, "development", switch=True)
    monkeypatch.setattr(settings, "jwt_secret", "development-only-secret-not-for-production")

    settings.assert_startable()

    assert settings.docs_enabled is True
    assert settings.resolved_log_level == "DEBUG"
    assert settings.refresh_cookie_secure_effective is False
