import html
import os
import shutil
import tempfile
import time

from pyrogram import Client
from pyrogram.enums import ChatMemberStatus
from pyrogram.types import ChatMemberUpdated, Message

from telegram_modbot.i18n import t
from telegram_modbot.infrastructure.database import (
    ev_log,
    get_group,
    group_add,
    group_del,
    groups_detail,
    membership_add,
    refresh_enabled,
    scam_seen,
    set_group,
    stat_get,
    stat_inc,
    warns_inc,
    warns_reset,
    wl_add,
    wl_all,
)
from telegram_modbot.infrastructure.nudenet import score_image, score_video
from telegram_modbot.infrastructure.observability.context_kurigram import log_context
from telegram_modbot.infrastructure.state import ADMINS, ENABLED
from telegram_modbot.infrastructure.telegram import app, known_id
from telegram_modbot.modules.analytics.application import (
    _present,
    make_chart,
    msg_type,
    stats_report,
)
from telegram_modbot.modules.moderation.application import (
    act_ban_custom,
    act_scam_repeat_warn,
    act_scam_suspicious,
    act_suspicious,
    cmd_target,
    del_recent,
    load_all_admins,
    logmsg,
    mention,
)
from telegram_modbot.modules.moderation.domain import MUTED, UNMUTED, parse_duration
from telegram_modbot.modules.scam.domain import (
    SCAM_BAN_THRESHOLD,
    SCAM_REPEAT_COUNT,
    SCAM_REPEAT_MIN_CHARS,
    SCAM_REPEAT_WINDOW_SEC,
    SCAM_SUSPICIOUS_THRESHOLD,
    _extract_text_for_scam,
    _fingerprint,
    scam_score_and_hits,
)


@log_context
async def addhere_cmd(client: Client, message: Message) -> None:
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    if message.from_user is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        u = message.from_user
        if not u or not message.chat:
            return
        cid = known_id(message.chat.id)
        mem = await app.get_chat_member(cid, known_id(u.id))
        if mem.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            return
        me = await app.get_me()
        mine = await app.get_chat_member(cid, known_id(me.id))
        if mine.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await message.reply(
                "⚠️ Avval meni shu guruhga ADMIN qiling (xabar o'chirish + ban "
                "huquqi bilan), keyin /addhere yozing."
            )
            return
        if cid in ENABLED:
            await message.reply("ℹ️ Bu guruh allaqachon qo'shilgan.")
            return
        await group_add(cid, message.chat.title or str(cid))
        await refresh_enabled()
        await load_all_admins()
        await message.reply("✅ Bu guruh moderatsiyaga qo'shildi.")
        await logmsg(
            f"➕ Guruh qo'shildi: {message.chat.title} (id <code>{cid}</code>) by {mention(u)}"
        )
    except Exception as e:
        print("addhere xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


# ----------------------- Xabar tinglovchi -----------------------
@log_context
async def on_message(client: Client, message: Message) -> None:
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    if message.from_user is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        cid = known_id(message.chat.id) if message.chat else None
        u = message.from_user
        if not u:
            return
        if cid is None:
            return
        if known_id(u.id) in ADMINS or known_id(u.id) in await wl_all():
            return
        st = message.sticker
        # Stickerlarni (static ham, video ham) to'liq skip qilamiz — false positive ko'paygan.
        if st:
            return

        # --------- Scammer pipeline (text + links) ----------
        scam_text = _extract_text_for_scam(message)
        scam_score, scam_hits = scam_score_and_hits(scam_text)
        scam_action = 0  # 0=none, 1=suspicious, 2=ban
        scam_reason = ""
        scam_fp = _fingerprint(scam_text)

        scam_repeat_warn = False

        if scam_text:
            # CTO-sifatida “tez ban”: indikatorlar soni >=2 bo‘lsa darhol ban.
            # Sizning qaroringiz:
            #  - hits >= 1: faqat delete
            #  - hits >= 2: delete + ban
            if len(scam_hits) >= 1:
                scam_action = 1
                scam_reason = f"hits:{scam_hits}"
            if len(scam_hits) >= 2:
                scam_action = 2
                scam_reason = f"hits:{scam_hits}"

            now = int(time.time())
            window_ts = now - SCAM_REPEAT_WINDOW_SEC
            rep = await scam_seen(cid, known_id(u.id), now, scam_fp, window_ts)
            # Repeat qoidasi (ban emas, faqat warn):
            # - oxirgi 10 daqiqa ichida
            # - bir xil fingerprint (fp) bo'yicha
            # - matn kamida 10 belgi
            # - "3 martadan ko'p" => rep >= 4
            if (
                scam_action != 2
                and len(scam_text) >= SCAM_REPEAT_MIN_CHARS
                and rep > SCAM_REPEAT_COUNT
            ):
                scam_repeat_warn = True
                scam_action = max(scam_action, 1)
                scam_reason = f"repeat_warn:{rep} in {SCAM_REPEAT_WINDOW_SEC}s"

            if scam_action != 2 and scam_score >= SCAM_BAN_THRESHOLD:
                scam_action = 2
                scam_reason = f"score:{scam_score:.2f} hits:{scam_hits}"
            elif scam_action != 2 and scam_score >= SCAM_SUSPICIOUS_THRESHOLD:
                scam_action = 1
                scam_reason = f"score:{scam_score:.2f} hits:{scam_hits}"

        # --------- NSFW pipeline (media) ----------
        is_video = bool(message.video or message.animation or message.video_note)
        is_media = bool(
            message.photo
            or is_video
            or (
                message.document
                and (message.document.mime_type or "").startswith(("image/", "video/"))
            )
        )

        nsfw_action = 0  # 0=none, 1=suspicious, 2=ban
        nsfw_score = 0.0
        nsfw_labels: list[str] = []
        nsfw_is_video = False

        if is_media:
            check_video = int(await get_group(cid, "check_video"))
            threshold = float(await get_group(cid, "threshold"))
            suspicious_low = float(await get_group(cid, "suspicious_low"))
            frames = int(await get_group(cid, "video_frames"))

            if not (not is_video or check_video):
                nsfw_action = 0
            else:
                tmp = tempfile.mkdtemp(prefix="modmsg_")
                try:
                    path = await message.download(file_name=os.path.join(tmp, "m"))
                    if not path:
                        return
                    if not isinstance(path, str):
                        raise TypeError("download returned no path")
                    await stat_inc("scanned")
                    if is_video:
                        nsfw_score, nsfw_labels = score_video(path, frames, threshold)
                        nsfw_is_video = True
                    else:
                        nsfw_score, nsfw_labels = score_image(path, threshold)
                        nsfw_is_video = False
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)

                if nsfw_score >= threshold:
                    nsfw_action = 2
                elif nsfw_score >= suspicious_low:
                    nsfw_action = 1

        # --------- Final decision (max strict) ----------
        if max(scam_action, nsfw_action) == 2:
            if nsfw_action == 2:
                # NSFW ban matni (siz tanlagan)
                kind = "video" if nsfw_is_video else "rasm"
                detail = f"NSFW {kind} | skor {nsfw_score:.2f} | {', '.join(nsfw_labels) or '-'}"
                if scam_action == 2:
                    detail += (
                        f"\nSCAM: score={scam_score:.2f} hits={scam_hits} reason={scam_reason}"
                    )
                await act_ban_custom(
                    message,
                    u,
                    detail=detail,
                    chat_text=f"🚫 {mention(u)} 18+ NSFW kontent aniqlandi! "
                    f"Xabar o‘chirildi va ban qilindi.",
                )
            else:
                # Scammer ban matni
                detail = f"SCAM: score={scam_score:.2f} hits={scam_hits} reason={scam_reason}"
                await act_ban_custom(
                    message,
                    u,
                    detail=detail,
                    chat_text=t("ban-scam-chat", user=mention(u)),
                )
        elif max(scam_action, nsfw_action) == 1:
            # Delete qilamiz; ban qilmaymiz.
            if nsfw_action == 1:
                await act_suspicious(message, u, nsfw_score, nsfw_is_video)
            elif scam_action == 1:
                if scam_repeat_warn:
                    await act_scam_repeat_warn(message, u, scam_score, scam_hits, scam_reason)
                else:
                    await act_scam_suspicious(message, u, scam_score, scam_hits)
    except Exception as e:
        print("on_message xato:", type(e).__name__, e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


@log_context
async def cmd(client: Client, message: Message) -> None:
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    parts = (message.text or "").split()
    c = parts[0].lower().lstrip("/").split("@")[0]
    arg = parts[1] if len(parts) > 1 else None
    try:
        cid = known_id(message.chat.id) if message.chat else None
        if cid is None:
            return
        if c == "modhelp":
            await message.reply(
                "🤖 <b>Moderatsiya buyruqlari</b>\n\n"
                "<b>Qo'lda jazo</b> (reply yoki @user/id):\n"
                "/ban [sabab] — chetlatish + so'nggi xabarlarni tozalash\n"
                "/unban — chetlatishni bekor qilish\n"
                "/kick — chiqarish (qayta kira oladi)\n"
                "/mute [1h] [sabab] — vaqtinchalik jim qilish\n"
                "/unmute — jimlikdan chiqarish\n"
                "/warn [sabab] — ogohlantirish (N marta → ban)\n\n"
                "<b>Sozlamalar</b>:\n"
                "/threshold &lt;0-1&gt; · /suspicious_low &lt;0-1&gt;\n"
                "/frames &lt;n&gt; · /video on|off · /warn_limit &lt;n&gt;\n"
                "/whitelist &lt;id&gt; · /modstats\n\n"
                "<b>Analitika</b>: /stats — guruh statistikasi + grafik\n\n"
                "<b>Guruhlar</b>: /addhere · /delhere · /groups"
            )
        elif c == "threshold" and arg:
            await set_group(cid, "threshold", max(0.0, min(1.0, float(arg))))
            await message.reply(f"✅ threshold({cid}) = {await get_group(cid, 'threshold')}")
        elif c == "suspicious_low" and arg:
            await set_group(cid, "suspicious_low", max(0.0, min(1.0, float(arg))))
            await message.reply(
                f"✅ suspicious_low({cid}) = {await get_group(cid, 'suspicious_low')}"
            )
        elif c == "frames" and arg:
            await set_group(cid, "video_frames", int(arg))
            await message.reply(
                f"✅ video_frames({cid}) = {int(await get_group(cid, 'video_frames'))}"
            )
        elif c == "video" and arg:
            await set_group(cid, "check_video", 1 if arg.lower() == "on" else 0)
            await message.reply(f"✅ check_video({cid}) = {arg.lower()}")
        elif c == "warn_limit" and arg:
            await set_group(cid, "warn_limit", int(arg))
            await message.reply(f"✅ warn_limit({cid}) = {int(await get_group(cid, 'warn_limit'))}")
        elif c == "whitelist" and arg:
            await wl_add(int(arg))
            await message.reply(f"✅ whitelist + {arg}")
        elif c == "modstats":
            scanned, banned = await stat_get("scanned"), await stat_get("banned")
            manual, suspicious = await stat_get("manual_ban"), await stat_get("suspicious")
            threshold_now = await get_group(cid, "threshold")
            frames_now = int(await get_group(cid, "video_frames"))
            video_now = int(await get_group(cid, "check_video"))
            await message.reply(
                f"📊 Statistika:\nscanned: {scanned}\nbanned: {banned}\n"
                f"manual_ban: {manual}\n"
                f"suspicious: {suspicious}\n"
                f"— threshold={threshold_now} "
                f"frames={frames_now} "
                f"video={video_now}"
            )
        elif c == "groups":
            gs = await groups_detail()
            txt = "📋 Moderatsiya guruhlari:\n" + "\n".join(
                f"• {html.escape(t or '')} (<code>{cid}</code>)" for cid, t in gs
            )
            await message.reply(txt if gs else "Guruh yo'q")
        elif c == "delhere":
            await group_del(known_id(message.chat.id))
            await refresh_enabled()
            await message.reply("✅ Bu guruh moderatsiyadan olib tashlandi.")
    except Exception as e:
        await message.reply(f"xato: {e}")


@log_context
async def modcmd(client: Client, message: Message) -> None:
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    if message.from_user is None:
        raise RuntimeError("unexpected None from Telegram")
    c = (message.text or "").split()[0].lower().lstrip("/").split("@")[0]
    chat = message.chat
    admin = message.from_user
    try:
        target, extra = await cmd_target(message)
        if not target:
            await message.reply(f"⚠️ Reply qiling yoki /{c} @user|id ko'rsating.")
            return
        if known_id(target.id) in ADMINS:
            await message.reply("⚠️ Himoyalangan (admin) foydalanuvchiga nisbatan bo'lmaydi.")
            return
        if c == "ban":
            reason = " ".join(extra).strip()
            await del_recent(known_id(chat.id), known_id(target.id), 50)
            await app.ban_chat_member(known_id(chat.id), known_id(target.id))
            await stat_inc("manual_ban")
            await app.send_message(
                known_id(chat.id),
                f"🚫 {mention(target)} chetlatildi."
                + (f"\nSabab: {html.escape(reason)}" if reason else ""),
            )
            await logmsg(
                f"🔨 MANUAL BAN: {mention(target)} (id <code>{known_id(target.id)}</code>) — "
                f"admin {mention(admin)} | {html.escape(chat.title or '')} | sabab: {reason or '-'}"
            )
        elif c == "unban":
            await app.unban_chat_member(known_id(chat.id), known_id(target.id))
            await warns_reset(known_id(chat.id), known_id(target.id))
            await message.reply(f"✅ {mention(target)} chetlatishdan chiqarildi.")
            await logmsg(f"♻️ UNBAN: {mention(target)} — admin {mention(admin)}")
        elif c == "kick":
            await app.ban_chat_member(known_id(chat.id), known_id(target.id))
            await app.unban_chat_member(known_id(chat.id), known_id(target.id))
            await app.send_message(
                known_id(chat.id), f"👢 {mention(target)} chiqarildi (qayta kira oladi)."
            )
            await logmsg(
                f"👢 KICK: {mention(target)} — admin "
                f"{mention(admin)} | {html.escape(chat.title or '')}"
            )
        elif c == "mute":
            dur = parse_duration(extra[0]) if extra else None
            reason = " ".join(extra[1:] if dur else extra).strip()
            human = extra[0] if dur else "1h"
            await app.restrict_chat_member(
                known_id(chat.id),
                known_id(target.id),
                MUTED,
                until_date=int(time.time()) + (dur or 3600),  # type: ignore[arg-type]  # kurigram types datetime; int unchanged here, verify in PR2
            )
            await app.send_message(
                known_id(chat.id),
                f"🔇 {mention(target)} {human} jim qilindi."
                + (f"\nSabab: {html.escape(reason)}" if reason else ""),
            )
            await logmsg(
                f"🔇 MUTE {human}: {mention(target)} — admin "
                f"{mention(admin)} | sabab: {reason or '-'}"
            )
        elif c == "unmute":
            await app.restrict_chat_member(known_id(chat.id), known_id(target.id), UNMUTED)
            await message.reply(f"🔊 {mention(target)} jimlikdan chiqarildi.")
            await logmsg(f"🔊 UNMUTE: {mention(target)} — admin {mention(admin)}")
        elif c == "warn":
            reason = " ".join(extra).strip()
            cnt = await warns_inc(known_id(chat.id), known_id(target.id))
            limit = int(await get_group(known_id(chat.id), "warn_limit"))
            if cnt >= limit:
                await warns_reset(known_id(chat.id), known_id(target.id))
                await app.ban_chat_member(known_id(chat.id), known_id(target.id))
                await app.send_message(
                    known_id(chat.id),
                    f"🚫 {mention(target)} {limit} ogohlantirishdan so'ng chetlatildi.",
                )
                await logmsg(
                    f"🔨 WARN-BAN: {mention(target)} ({limit}/{limit}) — admin {mention(admin)}"
                )
            else:
                await app.send_message(
                    known_id(chat.id),
                    f"⚠️ {mention(target)} ogohlantirildi ({cnt}/{limit})."
                    + (f"\nSabab: {html.escape(reason)}" if reason else ""),
                )
                await logmsg(
                    f"⚠️ WARN {cnt}/{limit}: {mention(target)} — admin "
                    f"{mention(admin)} | sabab: {reason or '-'}"
                )
    except Exception as e:
        await message.reply(f"xato: {e}")


@log_context
async def on_activity(client: Client, message: Message) -> None:
    """Har bir xabarni metadata sifatida yozadi (admin/whitelist ham — bu faollik)."""
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    if message.from_user is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        u = message.from_user
        if not u or not message.chat:
            return
        ts = int(message.date.timestamp()) if message.date else int(time.time())
        txt = message.text or message.caption or ""
        await ev_log(known_id(message.chat.id), known_id(u.id), ts, msg_type(message), len(txt))
    except Exception as e:
        print("activity xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


@log_context
async def on_member(client: Client, cmu: ChatMemberUpdated) -> None:
    """A'zo kelishi/ketishini yozadi (ChatMemberUpdated)."""
    if cmu.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        if not cmu.chat or known_id(cmu.chat.id) not in ENABLED:
            return
        was = _present(cmu.old_chat_member)
        now = _present(cmu.new_chat_member)
        if was == now:
            return
        action = "join" if now else "leave"
        src = cmu.new_chat_member or cmu.old_chat_member
        uid = known_id(src.user.id) if (src and src.user) else 0
        await membership_add(known_id(cmu.chat.id), uid, int(time.time()), action)
    except Exception as e:
        print("member xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract


@log_context
async def stats_cmd(client: Client, message: Message) -> None:
    if message.chat is None:
        raise RuntimeError("unexpected None from Telegram")
    try:
        txt = await stats_report(known_id(message.chat.id))
        tmp = tempfile.mkdtemp(prefix="stats_")
        try:
            cpath = os.path.join(tmp, "stats.png")
            ok = False
            try:
                await make_chart(known_id(message.chat.id), cpath)
                ok = os.path.exists(cpath)  # noqa: ASYNC240  # shortcut: local tmp file, short check
            except Exception as e:
                print("chart xato:", e, flush=True)  # noqa: T201  # shortcut: operator console output is the CLI contract
            if ok:
                await app.send_photo(known_id(message.chat.id), cpath)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        await message.reply(txt, disable_web_page_preview=True)  # type: ignore[call-arg]  # pre-existing: see HANDOFF
    except Exception as e:
        await message.reply(f"stats xato: {e}")
