"""Runtime monitoring wiring: off without settings, and the bot runs inside the heartbeat."""

import asyncio
from types import SimpleNamespace

import pytest
import sentry_sdk

from telegram_modbot.infrastructure.database import group_add
from telegram_modbot.runtime import main as main_mod
from telegram_modbot.runtime import monitoring


def test_error_reporting_stays_off_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("sentry must not start without SENTRY_DSN")

    monkeypatch.setattr(monitoring, "SENTRY_DSN", "")
    monkeypatch.setattr(sentry_sdk, "init", forbidden)
    monitoring.start_error_reporting()


def test_bot_runs_until_idle_returns_without_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_idle() -> None:
        calls.append("idle")

    monkeypatch.setattr(monitoring, "HC_PING_KEY", "")
    monkeypatch.setattr(monitoring, "idle", fake_idle)
    asyncio.run(monitoring.run_until_stopped())
    assert calls == ["idle"]


class FakeStartApp:
    def __init__(self) -> None:
        self.handlers: list[object] = []
        self.stopped = False

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        self.stopped = True

    async def get_me(self) -> SimpleNamespace:
        return SimpleNamespace(id=1, username="modbot")

    def add_handler(self, handler: object, group: int = 0) -> None:
        self.handlers.append(handler)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeStartApp, list[str]]:
    app = FakeStartApp()
    handed: list[str] = []

    async def no_admins() -> None:
        return None

    async def no_log(_: str) -> None:
        return None

    async def hand_over() -> None:
        handed.append("run_until_stopped")

    # A known group skips the first-run bootstrap, which needs the target_chat_id setting.
    group_add(-1001, "test group")
    monkeypatch.setattr(main_mod, "app", app)
    monkeypatch.setattr(main_mod, "load_all_admins", no_admins)
    monkeypatch.setattr(main_mod, "logmsg", no_log)
    monkeypatch.setattr(main_mod, "run_until_stopped", hand_over)
    return app, handed


def test_main_registers_handlers_then_runs(started: tuple[FakeStartApp, list[str]]) -> None:
    app, handed = started
    asyncio.run(main_mod.main(check=False))
    assert handed == ["run_until_stopped"]
    assert len(app.handlers) == 8


def test_main_check_mode_stops_without_running(started: tuple[FakeStartApp, list[str]]) -> None:
    app, handed = started
    asyncio.run(main_mod.main(check=True))
    assert handed == []
    assert app.stopped is True
