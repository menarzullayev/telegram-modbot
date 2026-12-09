"""The Telegram watchdog's getMe has a timeout: a hung call is abandoned and the watchdog goes on."""

import asyncio
from typing import Any

import pytest

from telegram_modbot.infrastructure.observability import telemetry
from telegram_modbot.runtime import monitoring

pytestmark = pytest.mark.asyncio


async def test_a_hung_get_me_is_abandoned_and_the_watchdog_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(monitoring, "WATCHDOG_INTERVAL_S", 0.001)
    monkeypatch.setattr(monitoring, "PULSE_TIMEOUT_S", 0.02)
    calls: list[int] = []

    class FakeApp:
        async def get_me(self) -> Any:
            calls.append(1)
            await asyncio.sleep(3600)

    monkeypatch.setattr(monitoring, "telegram_app", FakeApp())
    task = asyncio.create_task(monitoring.telegram_watchdog(telemetry.LastTelegramOk()))
    await asyncio.sleep(0.2)
    task.cancel()

    assert len(calls) >= 3
