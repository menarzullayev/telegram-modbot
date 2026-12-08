import contextlib
import html
import time
from typing import Any

from pyrogram.enums import ChatMemberStatus
from pyrogram.types import ChatMember, Message
from sqlalchemy import desc, distinct, func, select

from telegram_modbot.infrastructure.database import (
    daily,
    day_of,
    event_hours,
    events,
    membership,
    run_select,
)
from telegram_modbot.infrastructure.telegram import app
from telegram_modbot.modules.moderation.domain import GONE_STATUS


def msg_type(m: Message) -> str:
    if m.photo:
        return "photo"
    if m.video:
        return "video"
    if m.animation:
        return "animation"
    if m.video_note:
        return "video_note"
    if m.sticker:
        return "sticker"
    if m.voice:
        return "voice"
    if m.audio:
        return "audio"
    if m.document:
        return "document"
    if m.text:
        return "text"
    return "other"


def _present(m: ChatMember | None) -> bool:
    if not m:
        return False
    if m.status in GONE_STATUS:
        return False
    if m.status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(m, "is_member", False))
    return True


def _bar(v: float, mx: float, width: int = 10) -> str:
    if mx <= 0:
        return ""
    f = round(width * v / mx)
    return "█" * f + "░" * (width - f)


async def stats_report(chat_id: int) -> str:
    now = int(time.time())
    today = day_of(now)
    d7 = day_of(now - 6 * 86400)
    d30 = day_of(now - 29 * 86400)

    def msgs_sum(*conds: Any) -> Any:
        return select(func.coalesce(func.sum(daily.c.msgs), 0)).where(
            daily.c.chat_id == chat_id, *conds
        )

    def memc(action: str, dt: int) -> Any:
        return (
            select(func.count())
            .select_from(membership)
            .where(
                membership.c.chat_id == chat_id,
                membership.c.action == action,
                membership.c.ts >= now - dt * 86400,
            )
        )

    m_today = (await run_select(msgs_sum(daily.c.day == today)))[0][0]
    m_7 = (await run_select(msgs_sum(daily.c.day >= d7)))[0][0]
    m_30 = (await run_select(msgs_sum(daily.c.day >= d30)))[0][0]
    m_total = (await run_select(msgs_sum()))[0][0]
    dau = (
        await run_select(
            select(func.count(distinct(daily.c.user_id))).where(
                daily.c.chat_id == chat_id, daily.c.day == today
            )
        )
    )[0][0]
    wau = (
        await run_select(
            select(func.count(distinct(daily.c.user_id))).where(
                daily.c.chat_id == chat_id, daily.c.day >= d7
            )
        )
    )[0][0]
    mau = (
        await run_select(
            select(func.count(distinct(daily.c.user_id))).where(
                daily.c.chat_id == chat_id, daily.c.day >= d30
            )
        )
    )[0][0]

    j7, l7 = (await run_select(memc("join", 7)))[0][0], (await run_select(memc("leave", 7)))[0][0]
    j30 = (await run_select(memc("join", 30)))[0][0]
    l30 = (await run_select(memc("leave", 30)))[0][0]
    top = await run_select(
        select(daily.c.user_id, func.sum(daily.c.msgs).label("c"))
        .where(daily.c.chat_id == chat_id, daily.c.day >= d30)
        .group_by(daily.c.user_id)
        .order_by(desc("c"))
        .limit(10)
    )
    media = await run_select(
        select(events.c.mtype, func.count())
        .where(events.c.chat_id == chat_id, events.c.ts >= now - 30 * 86400)
        .group_by(events.c.mtype)
        .order_by(desc(func.count()))
    )

    names: dict[int, str] = {}
    ids = [r[0] for r in top]
    if ids:
        with contextlib.suppress(Exception):
            res = await app.get_users(ids)
            for us in res if isinstance(res, list) else [res]:
                names[us.id] = (
                    ("@" + us.username) if us.username else (us.first_name or f"id{us.id}")
                )

    lines = ["📊 <b>Guruh statistikasi</b>\n"]
    lines.append("<b>📨 Xabarlar</b>")
    lines.append(f"• Bugun: <b>{m_today}</b>  ·  7 kun: <b>{m_7}</b>")
    lines.append(f"• 30 kun: <b>{m_30}</b>  ·  Jami: <b>{m_total}</b>\n")
    lines.append("<b>👥 Faol a'zolar</b>")
    lines.append(
        f"• DAU (bugun): <b>{dau}</b>  ·  WAU (7k): <b>{wau}</b>  ·  MAU (30k): <b>{mau}</b>\n"
    )
    lines.append("<b>📈 A'zo o'sishi</b>")
    lines.append(f"• 7 kun: +{j7} / −{l7}  =  <b>{j7 - l7:+d}</b>")
    lines.append(f"• 30 kun: +{j30} / −{l30}  =  <b>{j30 - l30:+d}</b>\n")

    if top:
        mx = top[0][1]
        lines.append("<b>🏆 Top faol a'zolar (30 kun)</b>")
        for i, (uid, cnt) in enumerate(top, 1):
            nm = html.escape(names.get(uid, f"id{uid}"))
            medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
            lines.append(f"{medal} {nm} — {cnt}  <code>{_bar(cnt, mx)}</code>")
        lines.append("")

    if media:
        lines.append("<b>🗂 Media taqsimoti (30 kun)</b>")
        lines.append("  ".join(f"{t}:{n}" for t, n in media if t != "text") or "—")
    return "\n".join(lines)


async def make_chart(chat_id: int, path: str) -> None:
    now = int(time.time())
    days = [day_of(now - (29 - i) * 86400) for i in range(30)]
    dmap: dict[Any, Any] = dict(
        await run_select(
            select(daily.c.day, func.sum(daily.c.msgs))
            .where(daily.c.chat_id == chat_id, daily.c.day >= days[0])
            .group_by(daily.c.day)
        )
    )
    # SUM() is DECIMAL on MySQL and matplotlib rejects it: plain ints for every engine.
    yvals = [int(dmap.get(d, 0)) for d in days]
    hours = await event_hours(chat_id, now - 7 * 86400)
    hvals = [hours.get(h, 0) for h in range(24)]

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 7))
    ax1.plot(range(30), yvals, marker="o", color="#2b8a3e", linewidth=2)
    ax1.fill_between(range(30), yvals, alpha=0.2, color="#2b8a3e")
    ax1.set_title("Kunlik xabarlar (oxirgi 30 kun)")
    idx = [0, 9, 19, 29]
    ax1.set_xticks(idx)
    ax1.set_xticklabels([days[i][5:] for i in idx])
    ax1.grid(alpha=0.3)
    ax2.bar(range(24), hvals, color="#1971c2")
    ax2.set_title("Soatlik faollik (oxirgi 7 kun)")
    ax2.set_xticks(range(0, 24, 2))
    ax2.set_xlabel("soat")
    ax2.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)
