"""The heartbeat's health check bounds the database ping: a hung database makes the process unhealthy."""

import asyncio
from typing import Any

import pytest

from telegram_modbot.infrastructure.observability import health

pytestmark = pytest.mark.asyncio


async def test_a_hung_database_ping_makes_the_process_unhealthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeApp:
        async def get_me(self) -> Any:
            return None

    async def hung_ping() -> bool:
        await asyncio.sleep(3600)
        return True

    monkeypatch.setattr(health, "app", FakeApp())
    monkeypatch.setattr(health, "ping", hung_ping)

    assert await asyncio.wait_for(health.healthy(), timeout=5) is False
