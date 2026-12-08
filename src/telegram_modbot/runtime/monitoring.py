"""Monitoring wiring: error reporting at startup and the heartbeat around the running bot."""

from pyrogram import idle

from telegram_modbot.config import ENVIRONMENT, HC_PING_KEY, SENTRY_DSN
from telegram_modbot.infrastructure.observability.errors import init_error_reporting
from telegram_modbot.infrastructure.observability.health import healthy
from telegram_modbot.infrastructure.observability.heartbeat import heartbeat

SLUG = "telegram-modbot-bot"


def start_error_reporting() -> None:
    init_error_reporting(SENTRY_DSN or None, ENVIRONMENT)


async def run_until_stopped() -> None:
    async with heartbeat(HC_PING_KEY or None, SLUG, healthy):
        await idle()  # type: ignore[no-untyped-call]  # pyrogram's idle() has no annotations
