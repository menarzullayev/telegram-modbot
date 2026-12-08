import asyncio

from pyrogram import filters
from pyrogram.handlers import ChatMemberUpdatedHandler, EditedMessageHandler, MessageHandler

from telegram_modbot.infrastructure.database import (
    db_init,
    get,
    get_int,
    group_add,
    groups_all,
    refresh_enabled,
)
from telegram_modbot.infrastructure.observability.logging import configure_logging
from telegram_modbot.infrastructure.state import _BG_TASKS, ADMINS, ENABLED
from telegram_modbot.infrastructure.telegram import app
from telegram_modbot.modules.moderation.application import load_all_admins, logmsg, periodic_refresh
from telegram_modbot.modules.moderation.domain import CMDS, MODCMDS
from telegram_modbot.presentation.bot.filters import admin_f, enabled_f
from telegram_modbot.presentation.bot.handlers import (
    addhere_cmd,
    cmd,
    modcmd,
    on_activity,
    on_member,
    on_message,
    stats_cmd,
)
from telegram_modbot.runtime.monitoring import run_until_stopped, start_error_reporting


async def main(check: bool = False) -> None:
    configure_logging()
    start_error_reporting()
    await db_init()
    if not await groups_all():
        await group_add(await get_int("target_chat_id"), "(initial)")
    await refresh_enabled()
    await app.start()
    me = await app.get_me()
    await load_all_admins()
    if check:
        await logmsg(
            f"✅ [CHECK] ulanish OK | @{me.username} | guruhlar={len(ENABLED)} | "
            f"adminlar={len(ADMINS)}"
        )
        print(f"✅ CHECK OK | @{me.username} | guruhlar={len(ENABLED)} | adminlar={len(ADMINS)}")  # noqa: T201  # shortcut: operator console output is the CLI contract
        await app.stop()
        return
    app.add_handler(
        MessageHandler(on_message, enabled_f & ~filters.service & ~filters.me),
        group=0,
    )
    app.add_handler(
        EditedMessageHandler(on_message, enabled_f & ~filters.service & ~filters.me),
        group=0,
    )
    app.add_handler(
        MessageHandler(cmd, enabled_f & admin_f & filters.command(CMDS)),
        group=1,
    )
    app.add_handler(
        MessageHandler(addhere_cmd, filters.command(["addhere"]) & filters.group),
        group=2,
    )
    app.add_handler(
        MessageHandler(modcmd, enabled_f & admin_f & filters.command(MODCMDS)),
        group=3,
    )
    # Analitika: har bir xabarni metadata sifatida yozish (admin/whitelist ham)
    app.add_handler(
        MessageHandler(on_activity, enabled_f & ~filters.service & ~filters.me),
        group=5,
    )
    # /stats — hammaga ochiq (leaderboard ommaviy)
    app.add_handler(
        MessageHandler(stats_cmd, enabled_f & filters.command(["stats"])),
        group=6,
    )
    # A'zo kelishi/ketishi
    app.add_handler(ChatMemberUpdatedHandler(on_member), group=7)
    _BG_TASKS.append(asyncio.create_task(periodic_refresh()))
    await logmsg(
        f"🤖 Moderatsiya ishga tushdi | @{me.username} | guruhlar={len(ENABLED)} | "
        f"threshold={await get('threshold')} | adminlar={len(ADMINS)}"
    )
    print(  # noqa: T201  # shortcut: operator console output is the CLI contract
        f"✅ ishga tushdi | guruhlar={len(ENABLED)} | adminlar={len(ADMINS)}",
        flush=True,
    )
    await run_until_stopped()
    await app.stop()
