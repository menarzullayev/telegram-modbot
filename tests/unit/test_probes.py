"""Userbot probes: /health, /ready (DB and a recent Telegram call; no call per request), /metrics,
the watchdog that records the call, and JSON logs (0008.22)."""

import asyncio
import io
import json
import logging
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from telegram_modbot.infrastructure.observability import probes, telemetry
from telegram_modbot.infrastructure.observability.logging_setup import configure_logging
from telegram_modbot.runtime import monitoring


async def _answer(value: bool) -> bool:
    return value


async def _client(last: telemetry.LastTelegramOk, db_ok: bool) -> Any:
    client = TestClient(TestServer(probes.build_app(last, lambda: _answer(db_ok))))
    await client.start_server()
    return client


async def _get(last: telemetry.LastTelegramOk, db_ok: bool, path: str) -> tuple[int, str]:
    client = await _client(last, db_ok)
    try:
        response = await client.get(path)
        return response.status, await response.text()
    finally:
        await client.close()


def test_health_is_live_without_db_or_telegram() -> None:
    status, _ = asyncio.run(_get(telemetry.LastTelegramOk(), db_ok=False, path="/health"))
    assert status == 200


def test_ready_is_503_before_a_telegram_call() -> None:
    status, body = asyncio.run(_get(telemetry.LastTelegramOk(), db_ok=True, path="/ready"))
    assert status == 503
    assert '"telegram_recent": false' in body


def test_ready_is_200_with_db_and_a_recent_call() -> None:
    last = telemetry.LastTelegramOk()
    last.mark()
    status, body = asyncio.run(_get(last, db_ok=True, path="/ready"))
    assert status == 200
    assert '"db": true' in body


def test_ready_is_503_when_the_db_fails() -> None:
    last = telemetry.LastTelegramOk()
    last.mark()
    status, _ = asyncio.run(_get(last, db_ok=False, path="/ready"))
    assert status == 503


def test_ready_is_503_when_the_last_call_is_stale() -> None:
    now = [1_000.0]
    last = telemetry.LastTelegramOk(clock=lambda: now[0])
    last.mark()
    now[0] += telemetry.READY_WINDOW_S + 1
    status, _ = asyncio.run(_get(last, db_ok=True, path="/ready"))
    assert status == 503


def test_metrics_expose_the_userbot_series() -> None:
    status, body = asyncio.run(_get(telemetry.LastTelegramOk(), db_ok=True, path="/metrics"))
    assert status == 200
    assert "modbot_telegram_ok_timestamp_seconds" in body
    assert "modbot_telegram_errors_total" in body


def test_probe_port_defaults_and_reads_the_env() -> None:
    assert probes.port_from_env(None) == probes.DEFAULT_PORT
    assert probes.port_from_env("9060") == 9060


def test_watchdog_records_a_successful_call(monkeypatch: pytest.MonkeyPatch) -> None:
    last = telemetry.LastTelegramOk()
    calls: list[str] = []

    class FakeApp:
        async def get_me(self) -> None:
            calls.append("get_me")

    async def stop_after_one(_seconds: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(monitoring, "telegram_app", FakeApp())
    monkeypatch.setattr(asyncio, "sleep", stop_after_one)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(monitoring.telegram_watchdog(last))

    assert calls == ["get_me"]
    assert last.recent() is True


def test_logs_are_one_json_line() -> None:
    stream = io.StringIO()
    configure_logging(stream=stream)

    logging.getLogger("telegram_modbot.test").warning("probe-check")

    record = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert record["event"] == "probe-check"
    assert record["level"] == "warning"
