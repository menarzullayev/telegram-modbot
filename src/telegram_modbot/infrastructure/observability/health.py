"""Health of this process for the heartbeat: Telegram answers and the database is readable."""

import asyncio

from telegram_modbot.infrastructure.database import db
from telegram_modbot.infrastructure.telegram import app

TELEGRAM_TIMEOUT_S = 10


async def healthy() -> bool:
    try:
        await asyncio.wait_for(app.get_me(), timeout=TELEGRAM_TIMEOUT_S)
    except Exception:
        return False
    try:
        conn = db()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except Exception:
        return False
    return True
