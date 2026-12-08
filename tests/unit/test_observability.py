"""Heartbeat (Healthchecks.io) and error reporting (Sentry) behaviour, without network access."""

import asyncio
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
import sentry_sdk

from telegram_modbot.infrastructure.observability import errors, health, heartbeat

SLUG = "telegram-modbot-bot"
KEY = "test-ping-key"
REDACT_ME = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef1234"


class FakeResponse:
    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get(self, url: str) -> FakeResponse:
        self.urls.append(url)
        return FakeResponse()


@pytest.mark.parametrize("signal", ["", "/start", "/fail"])
def test_every_ping_carries_create_1(signal: str) -> None:
    session = FakeSession()
    asyncio.run(heartbeat.ping(session, KEY, SLUG, signal))  # type: ignore[arg-type]
    assert session.urls == [f"https://hc-ping.com/{KEY}/{SLUG}{signal}?create=1"]


def test_no_key_means_no_monitoring(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("no HTTP session may be opened without HC_PING_KEY")

    monkeypatch.setattr(aiohttp, "ClientSession", forbidden)

    async def healthy() -> bool:
        return True

    async def body() -> str:
        async with heartbeat.heartbeat(None, SLUG, healthy):
            return "ran"

    assert asyncio.run(body()) == "ran"


def test_scrub_removes_extra_and_redacts_tokens() -> None:
    event: dict[str, Any] = {
        "logentry": {"message": f"bad token {REDACT_ME} for user 9"},
        "extra": {"uid": 9},
        "exception": {"values": [{"value": f"url https://api/bot{REDACT_ME}/getMe"}]},
    }
    cleaned = errors.scrub(event, {})  # type: ignore[arg-type]
    assert "extra" not in cleaned
    assert REDACT_ME not in str(cleaned)
    assert cleaned["logentry"] == {"message": "bad token [token] for user 9"}


def test_error_reporting_off_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("sentry must not start without SENTRY_DSN")

    monkeypatch.setattr(sentry_sdk, "init", forbidden)
    errors.init_error_reporting(None, "dev")
    errors.init_error_reporting("", "dev")


def test_health_fails_when_telegram_does_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    class Down:
        async def get_me(self) -> None:
            raise ConnectionError("no route")

    monkeypatch.setattr(health, "app", Down())
    assert asyncio.run(health.healthy()) is False


def test_health_passes_with_telegram_and_database(monkeypatch: pytest.MonkeyPatch) -> None:
    class Up:
        async def get_me(self) -> SimpleNamespace:
            return SimpleNamespace(id=1)

    monkeypatch.setattr(health, "app", Up())
    assert asyncio.run(health.healthy()) is True
