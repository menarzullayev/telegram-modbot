import asyncio
import contextlib
import html
import time

from pyrogram.enums import ChatMembersFilter
from pyrogram.types import Message, User

from telegram_modbot.infrastructure.database import (
    analytics_prune,
    db,
    get_int,
    refresh_enabled,
    stat_inc,
)
from telegram_modbot.infrastructure.state import ADMINS, ENABLED
from telegram_modbot.infrastructure.telegram import app, known_id


def uname(u: User) -> str:
    return ("@" + u.username) if u.username else (u.first_name or f"id{known_id(u.id)}")


def mention(u: User) -> str:
    return f"<a href='tg://user?id={known_id(u.id)}'>{html.escape(u.first_name or uname(u))}</a>"


async def logmsg(text: str) -> None:
    try:
        await app.send_message(get_int("log_channel_id"), text, disable_web_page_preview=True)
    except Exception as e:
        print("log xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


async def load_all_admins() -> None:
    ADMINS.clear()
    me = await app.get_me()
    ADMINS.add(known_id(me.id))
    for cid in list(ENABLED):
        try:
            async for m in app.get_chat_members(cid, filter=ChatMembersFilter.ADMINISTRATORS):
                if m.user:
                    ADMINS.add(known_id(m.user.id))
        except Exception as e:
            print("admin load xato", cid, e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


async def periodic_refresh() -> None:
    while True:
        await asyncio.sleep(1800)
        try:
            refresh_enabled()
            await load_all_admins()
            analytics_prune()
        except Exception as e:
            print("refresh xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


# ----------------------- Harakatlar -----------------------
async def act_ban(message: Message, u: User, s: float, labels: list[str], is_video: bool) -> None:
    kind = "video" if is_video else "rasm"
    detail = f"NSFW {kind} | skor {s:.2f} | {', '.join(labels) or '-'}"
    await act_ban_custom(
        message,
        u,
        detail=detail,
        chat_text=f"🚫 {mention(u)} 18+ NSFW kontent aniqlandi! Xabar o‘chirildi va ban qilindi.",
    )


async def act_ban_custom(message: Message, u: User, detail: str, chat_text: str) -> None:
    """Ban qilish uchun umumiy funksiya (NSFW/scam uchun)."""
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        with contextlib.suppress(Exception):
            await message.delete()
        await app.ban_chat_member(known_id(message.chat.id), known_id(u.id))
        stat_inc("banned")
        c = db()
        c.execute(
            "INSERT INTO bans VALUES(?,?,?,?)",
            (known_id(u.id), uname(u), int(time.time()), detail),
        )
        c.commit()
        c.close()
        await app.send_message(known_id(message.chat.id), chat_text)
        await logmsg(f"🔴 BAN: {mention(u)} (id <code>{known_id(u.id)}</code>)\n{detail}")
    except Exception as e:
        await logmsg(f"❌ ban xato {known_id(u.id)}: {e}")


async def act_suspicious(message: Message, u: User, s: float, is_video: bool) -> None:
    kind = "video" if is_video else "rasm"
    stat_inc("suspicious")
    with contextlib.suppress(Exception):
        await message.delete()
    await logmsg(
        f"🟠 SHUBHALI {kind} (skor {s:.2f}) — xabar o'chirildi, BAN YO'Q. "
        f"{mention(u)} (id <code>{known_id(u.id)}</code>). Admin ko'rib chiqsin."
    )


async def act_scam_suspicious(
    message: Message, u: User, scam_score: float, hits: list[str]
) -> None:
    stat_inc("suspicious")
    with contextlib.suppress(Exception):
        await message.delete()
    await logmsg(
        f"🟠 SHUBHALI SCAM (skor {scam_score:.2f}) hits={hits} — xabar o‘chirildi, BAN YO‘Q. "
        f"{mention(u)} (id <code>{known_id(u.id)}</code>)."
    )


async def act_scam_repeat_warn(
    message: Message,
    u: User,
    scam_score: float,
    hits: list[str],
    reason: str,
) -> None:
    """Bir xil scam xabarini qayta-qayta yuborgan uchun ogohlantirish."""
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    stat_inc("suspicious")
    with contextlib.suppress(Exception):
        await message.delete()
    await app.send_message(
        known_id(message.chat.id),
        f"⚠️ {mention(u)} bir xil shubhali xabarni takrorlamang. Ogohlantirildingiz."
        f" (reason: {reason})",
    )
    await logmsg(
        f"🟡 SCAM-REPEAT WARN (skor {scam_score:.2f}) hits={hits} reason={reason} "
        f"{mention(u)} (id <code>{known_id(u.id)}</code>)."
    )


async def resolve_arg_user(arg: str) -> User | None:
    if not arg:
        return None
    try:
        uid = int(arg) if arg.lstrip("-").isdigit() else arg
        return await app.get_users(uid)
    except Exception:
        return None


async def cmd_target(message: Message) -> tuple[User | None, list[str]]:
    if message.from_user is None:
        raise RuntimeError("unexpected None from Telegram")
    args = (message.text or "").split()[1:]
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user, args
    if args:
        return await resolve_arg_user(args[0]), args[1:]
    return None, []


async def del_recent(chat_id: int, user_id: int, limit: int = 50) -> None:
    ids = []
    try:
        async for m in app.search_messages(chat_id, from_user=user_id, limit=limit):
            ids.append(known_id(m.id))
    except Exception as e:
        print("del_recent xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract
    if ids:
        try:
            await app.delete_messages(chat_id, ids)
        except Exception as e:
            print("delete xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract
