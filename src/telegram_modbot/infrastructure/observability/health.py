"""Health of this process for the heartbeat: Telegram answers and the database is readable."""

import asyncio

from telegram_modbot.infrastructure.database import ping
from telegram_modbot.infrastructure.telegram import app

TELEGRAM_TIMEOUT_S = 10
DB_TIMEOUT_S = 2.0


async def healthy() -> bool:
    try:
        await asyncio.wait_for(app.get_me(), timeout=TELEGRAM_TIMEOUT_S)
        return await asyncio.wait_for(ping(), timeout=DB_TIMEOUT_S)
    except Exception:
        return False
