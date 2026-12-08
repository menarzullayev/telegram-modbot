"""Monitoring wiring: logs, error reporting, the heartbeat, the probes and the Telegram watchdog."""

import asyncio
import contextlib

from pyrogram import idle

from telegram_modbot.config import ENVIRONMENT, HC_PING_KEY, SENTRY_DSN
from telegram_modbot.infrastructure.database import db
from telegram_modbot.infrastructure.observability import probes, telemetry
from telegram_modbot.infrastructure.observability.errors import init_error_reporting
from telegram_modbot.infrastructure.observability.health import healthy
from telegram_modbot.infrastructure.observability.heartbeat import heartbeat
from telegram_modbot.infrastructure.observability.logging_setup import configure_logging
from telegram_modbot.infrastructure.telegram import app as telegram_app

SLUG = "telegram-modbot-bot"


LAST_OK = telemetry.LastTelegramOk()
WATCHDOG_INTERVAL_S = 60.0


def start_error_reporting() -> None:
    configure_logging()
    init_error_reporting(SENTRY_DSN or None, ENVIRONMENT)


def _db_ok() -> bool:
    try:
        conn = db()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except Exception:
        return False
    return True


async def telegram_watchdog(last: telemetry.LastTelegramOk) -> None:
    """Records a successful getMe every minute; /ready only reads the recorded time."""
    while True:
        try:
            await telegram_app.get_me()
            last.mark()
        except Exception:
            telemetry.TELEGRAM_ERRORS.inc()
        await asyncio.sleep(WATCHDOG_INTERVAL_S)


async def run_until_stopped() -> None:
    async with heartbeat(HC_PING_KEY or None, SLUG, healthy):
        runner = await probes.start(LAST_OK, _db_ok)
        watchdog = asyncio.create_task(telegram_watchdog(LAST_OK))
        try:
            await idle()  # type: ignore[no-untyped-call]  # pyrogram's idle() has no annotations
        finally:
            watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog
            await runner.cleanup()
