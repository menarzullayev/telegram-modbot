"""The heartbeat loop runs without a ping key (decision 0008.11c); the key only decides the pings."""

import asyncio
from typing import Any

import pytest

from telegram_modbot.infrastructure.observability import heartbeat

pytestmark = pytest.mark.asyncio


async def test_without_a_key_the_loop_evaluates_health_and_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(heartbeat, "INTERVAL", 0.001)
    checks: list[int] = []
    pings: list[Any] = []

    async def healthy() -> bool:
        checks.append(1)
        return True

    async def ping(*args: Any, **kwargs: Any) -> None:
        pings.append(args)

    monkeypatch.setattr(heartbeat, "ping", ping)
    async with heartbeat.heartbeat(None, "telegram-modbot-bot", healthy):
        await asyncio.sleep(0.05)

    assert len(checks) >= 2
    assert pings == []
