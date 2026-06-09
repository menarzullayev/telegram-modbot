#!/usr/bin/env python3
"""
@uzdevcommunity NSFW moderatsiya USERBOT — yagona fayl, production.
Userbot (kurigram) + NudeNet + SQLite + admin buyruqlar + log-kanal.

⚠️ MAXFIY: bu faylda token/session bor — OCHIQ joyga (public GitHub) QO'YMANG.

Ishga tushirish:  pip install -r requirements.txt  &&  python main.py
ffmpeg kerak (video tekshiruvi uchun).
"""

import asyncio
import glob
import html
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time

from pyrogram import Client, filters, idle
from pyrogram.enums import ChatMemberStatus, ChatMembersFilter, ParseMode
from pyrogram.handlers import (
    ChatMemberUpdatedHandler,
    EditedMessageHandler,
    MessageHandler,
)
from pyrogram.types import ChatPermissions

DB_PATH = os.getenv("MOD_DB", "moderation.db")
# =======================================================================

from config import (
    API_ID,
    API_HASH,
    SESSION_STRING,
    TARGET,
    LOG_CHANNEL,
    DEFAULTS,
    EXPLICIT,
    NUDENET_ONNX_PATH,
)
_DET = None
ADMINS: set[int] = set()


def detector():
    global _DET
    if _DET is None:
        from nudenet import NudeDetector

        _DET = NudeDetector(model_path=NUDENET_ONNX_PATH)
    return _DET


# ----------------------- SQLite -----------------------
def db():
    c = sqlite3.connect(DB_PATH)
    return c


def db_init():
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS whitelist(uid INTEGER PRIMARY KEY)")
    c.execute(
        "CREATE TABLE IF NOT EXISTS bans(uid INTEGER, uname TEXT, ts INTEGER, reason TEXT)"
    )
    c.execute("CREATE TABLE IF NOT EXISTS stats(k TEXT PRIMARY KEY, v INTEGER)")
    c.execute(
        "CREATE TABLE IF NOT EXISTS groups(chat_id INTEGER PRIMARY KEY, title TEXT, added_ts INTEGER)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS warns(chat_id INTEGER, user_id INTEGER, count INTEGER, PRIMARY KEY(chat_id, user_id))"
    )
    # --- Analitika (faqat metadata: kim/qachon/guruh/tur/uzunlik — matn YO'Q) ---
    c.execute(
        "CREATE TABLE IF NOT EXISTS events("
        "chat_id INTEGER, user_id INTEGER, ts INTEGER, mtype TEXT, mlen INTEGER)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS ix_events ON events(chat_id, ts)")
    # doimiy agregat (90 kundan keyin ham qoladi)
    c.execute(
        "CREATE TABLE IF NOT EXISTS daily("
        "chat_id INTEGER, day TEXT, user_id INTEGER, msgs INTEGER, "
        "PRIMARY KEY(chat_id, day, user_id))"
    )
    # a'zo o'sishi (kelish/ketish) — doimiy
    c.execute(
        "CREATE TABLE IF NOT EXISTS membership("
        "chat_id INTEGER, user_id INTEGER, ts INTEGER, action TEXT)"
    )
    c.execute("CREATE INDEX IF NOT EXISTS ix_membership ON membership(chat_id, ts)")
    for k, v in DEFAULTS.items():
        c.execute("INSERT OR IGNORE INTO settings(k,v) VALUES(?,?)", (k, float(v)))
    c.commit()
    c.close()


def get(k: str) -> float:
    c = db()
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    c.close()
    return float(r[0]) if r else float(DEFAULTS[k])


def setv(k, v):
    c = db()
    c.execute("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, float(v)))
    c.commit()
    c.close()


def stat_inc(k, n=1):
    c = db()
    c.execute(
        "INSERT INTO stats(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=v+?",
        (k, n, n),
    )
    c.commit()
    c.close()


def stat_get(k):
    c = db()
    r = c.execute("SELECT v FROM stats WHERE k=?", (k,)).fetchone()
    c.close()
    return r[0] if r else 0


def wl_add(uid):
    c = db()
    c.execute("INSERT OR IGNORE INTO whitelist(uid) VALUES(?)", (uid,))
    c.commit()
    c.close()


def wl_all():
    c = db()
    r = {x[0] for x in c.execute("SELECT uid FROM whitelist")}
    c.close()
    return r


# ----------------------- Guruhlar (dinamik) -----------------------
ENABLED: set[int] = set()
_BG_TASKS: list = []


def groups_all() -> set[int]:
    c = db()
    r = {x[0] for x in c.execute("SELECT chat_id FROM groups")}
    c.close()
    return r


def groups_detail():
    c = db()
    r = c.execute("SELECT chat_id, title FROM groups").fetchall()
    c.close()
    return r


def group_add(cid, title):
    c = db()
    c.execute(
        "INSERT OR REPLACE INTO groups(chat_id, title, added_ts) VALUES(?,?,?)",
        (cid, title, int(time.time())),
    )
    c.commit()
    c.close()


def group_del(cid):
    c = db()
    c.execute("DELETE FROM groups WHERE chat_id=?", (cid,))
    c.commit()
    c.close()


def refresh_enabled():
    ENABLED.clear()
    ENABLED.update(groups_all())


# ----------------------- Aniqlash -----------------------
def score_image(path):
    dets = detector().detect(path) or []

    def cl(d):
        return d.get("class") or d.get("label") or ""

    def sc(d):
        return float(d.get("score", 0.0))

    expl = [d for d in dets if cl(d) in EXPLICIT]
    s = max([sc(d) for d in expl], default=0.0)
    thr = get("threshold")
    labels = sorted({cl(d) for d in expl if sc(d) >= thr})
    return s, labels


def score_video(path, frames):
    tmp = tempfile.mkdtemp(prefix="mod_")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                path,
                "-vf",
                "fps=1",
                "-frames:v",
                str(int(frames)),
                os.path.join(tmp, "f%03d.jpg"),
            ],
            capture_output=True,
            timeout=120,
        )
        best, lab = 0.0, []
        for f in sorted(glob.glob(os.path.join(tmp, "*.jpg"))):
            s, lbl = score_image(f)
            if s > best:
                best, lab = s, lbl
        return best, lab
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ----------------------- Client -----------------------
app = Client(
    "modbot",
    api_id=API_ID,
    api_hash=API_HASH,
    session_string=SESSION_STRING,
    in_memory=True,
    parse_mode=ParseMode.HTML,
)


def uname(u):
    return ("@" + u.username) if u.username else (u.first_name or f"id{u.id}")


def mention(u):
    return f"<a href='tg://user?id={u.id}'>{html.escape(u.first_name or uname(u))}</a>"


async def logmsg(text):
    try:
        await app.send_message(LOG_CHANNEL, text, disable_web_page_preview=True)
    except Exception as e:
        print("log xato:", e, flush=True)


enabled_f = filters.create(lambda _, __, m: bool(m.chat) and m.chat.id in ENABLED)


async def load_all_admins():
    ADMINS.clear()
    me = await app.get_me()
    ADMINS.add(me.id)
    for cid in list(ENABLED):
        try:
            async for m in app.get_chat_members(
                cid, filter=ChatMembersFilter.ADMINISTRATORS
            ):
                if m.user:
                    ADMINS.add(m.user.id)
        except Exception as e:
            print("admin load xato", cid, e, flush=True)


async def periodic_refresh():
    while True:
        await asyncio.sleep(1800)
        try:
            refresh_enabled()
            await load_all_admins()
            analytics_prune()
        except Exception as e:
            print("refresh xato:", e, flush=True)


async def addhere_cmd(client, message):
    try:
        u = message.from_user
        if not u or not message.chat:
            return
        cid = message.chat.id
        mem = await app.get_chat_member(cid, u.id)
        if mem.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            return
        me = await app.get_me()
        mine = await app.get_chat_member(cid, me.id)
        if mine.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await message.reply(
                "⚠️ Avval meni shu guruhga ADMIN qiling (xabar o'chirish + ban "
                "huquqi bilan), keyin /addhere yozing."
            )
            return
        if cid in ENABLED:
            await message.reply("ℹ️ Bu guruh allaqachon qo'shilgan.")
            return
        group_add(cid, message.chat.title or str(cid))
        refresh_enabled()
        await load_all_admins()
        await message.reply("✅ Bu guruh moderatsiyaga qo'shildi.")
        await logmsg(
            f"➕ Guruh qo'shildi: {message.chat.title} (id <code>{cid}</code>) by {mention(u)}"
        )
    except Exception as e:
        print("addhere xato:", e, flush=True)


# ----------------------- Harakatlar -----------------------
async def act_ban(message, u, s, labels, is_video):
    kind = "video" if is_video else "rasm"
    detail = f"NSFW {kind} | skor {s:.2f} | {', '.join(labels) or '-'}"
    try:
        try:
            await message.delete()
        except Exception:
            # Media o'chirilmasa ham ban qilishni davom ettiramiz.
            pass
        await app.ban_chat_member(message.chat.id, u.id)
        stat_inc("banned")
        c = db()
        c.execute(
            "INSERT INTO bans VALUES(?,?,?,?)",
            (u.id, uname(u), int(time.time()), detail),
        )
        c.commit()
        c.close()
        await app.send_message(
            message.chat.id,
            f"🚫 {mention(u)} qoidabuzarlik uchun o'chirildi va chetlatildi.",
        )
        await logmsg(f"🔴 BAN: {mention(u)} (id <code>{u.id}</code>)\n{detail}")
    except Exception as e:
        await logmsg(f"❌ ban xato {u.id}: {e}")


async def act_suspicious(message, u, s, is_video):
    kind = "video" if is_video else "rasm"
    stat_inc("suspicious")
    try:
        await message.delete()
    except Exception:
        pass
    await logmsg(
        f"🟠 SHUBHALI {kind} (skor {s:.2f}) — xabar o'chirildi, BAN YO'Q. "
        f"{mention(u)} (id <code>{u.id}</code>). Admin ko'rib chiqsin."
    )


# ----------------------- Xabar tinglovchi -----------------------
async def on_message(client, message):
    try:
        u = message.from_user
        if not u:
            return
        if u.id in ADMINS or u.id in wl_all():
            return
        st = message.sticker
        # Faqat rasm va video skaner qilinadi.
        # Stickerlarni (static ham, video ham) to'liq skip qilamiz — false positive ko'paygan.
        if st:
            return
        is_video = bool(
            message.video or message.animation or message.video_note
        )
        is_media = bool(
            message.photo
            or is_video
            or (
                message.document
                and (message.document.mime_type or "").startswith(("image/", "video/"))
            )
        )
        if not is_media:
            return
        if is_video and not int(get("check_video")):
            return
        tmp = tempfile.mkdtemp(prefix="modmsg_")
        try:
            path = await message.download(file_name=os.path.join(tmp, "m"))
            if not path:
                return
            stat_inc("scanned")
            if is_video:
                s, labels = score_video(path, get("video_frames"))
            else:
                s, labels = score_image(path)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if s >= get("threshold"):
            await act_ban(message, u, s, labels, is_video)
        elif s >= get("suspicious_low"):
            await act_suspicious(message, u, s, is_video)
    except Exception as e:
        print("on_message xato:", type(e).__name__, e, flush=True)


# ----------------------- Admin buyruqlar -----------------------
def is_admin(_, __, m):
    return bool(m.from_user and m.from_user.id in ADMINS)


admin_f = filters.create(is_admin)


async def cmd(client, message):
    parts = (message.text or "").split()
    c = parts[0].lower().lstrip("/").split("@")[0]
    arg = parts[1] if len(parts) > 1 else None
    try:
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
                "/threshold &lt;0-1&gt; · /frames &lt;n&gt; · /video on|off\n"
                "/whitelist &lt;id&gt; · /modstats\n\n"
                "<b>Analitika</b>: /stats — guruh statistikasi + grafik\n\n"
                "<b>Guruhlar</b>: /addhere · /delhere · /groups"
            )
        elif c == "threshold" and arg:
            setv("threshold", max(0.0, min(1.0, float(arg))))
            await message.reply(f"✅ threshold = {get('threshold')}")
        elif c == "frames" and arg:
            setv("video_frames", int(arg))
            await message.reply(f"✅ video_frames = {int(get('video_frames'))}")
        elif c == "video" and arg:
            setv("check_video", 1 if arg.lower() == "on" else 0)
            await message.reply(f"✅ check_video = {arg.lower()}")
        elif c == "whitelist" and arg:
            wl_add(int(arg))
            await message.reply(f"✅ whitelist + {arg}")
        elif c == "modstats":
            await message.reply(
                f"📊 Statistika:\nscanned: {stat_get('scanned')}\nbanned: {stat_get('banned')}\n"
                f"manual_ban: {stat_get('manual_ban')}\n"
                f"suspicious: {stat_get('suspicious')}\n"
                f"— threshold={get('threshold')} frames={int(get('video_frames'))} "
                f"video={int(get('check_video'))}"
            )
        elif c == "groups":
            gs = groups_detail()
            txt = "📋 Moderatsiya guruhlari:\n" + "\n".join(
                f"• {html.escape(t or '')} (<code>{cid}</code>)" for cid, t in gs
            )
            await message.reply(txt if gs else "Guruh yo'q")
        elif c == "delhere":
            group_del(message.chat.id)
            refresh_enabled()
            await message.reply("✅ Bu guruh moderatsiyadan olib tashlandi.")
    except Exception as e:
        await message.reply(f"xato: {e}")


CMDS = [
    "modhelp",
    "threshold",
    "frames",
    "video",
    "whitelist",
    "modstats",
    "groups",
    "delhere",
]


# ----------------------- Manual moderatsiya buyruqlari -----------------------
MODCMDS = ["ban", "unban", "kick", "mute", "unmute", "warn"]
MUTED = ChatPermissions(
    can_send_messages=False,
    can_send_media_messages=False,
    can_send_other_messages=False,
    can_add_web_page_previews=False,
)
UNMUTED = ChatPermissions(
    can_send_messages=True,
    can_send_media_messages=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
)


def warns_inc(chat_id, user_id):
    c = db()
    c.execute(
        "INSERT INTO warns(chat_id, user_id, count) VALUES(?,?,1) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET count=count+1",
        (chat_id, user_id),
    )
    c.commit()
    r = c.execute(
        "SELECT count FROM warns WHERE chat_id=? AND user_id=?", (chat_id, user_id)
    ).fetchone()
    c.close()
    return r[0] if r else 1


def warns_reset(chat_id, user_id):
    c = db()
    c.execute("DELETE FROM warns WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    c.commit()
    c.close()


def parse_duration(s):
    m = re.fullmatch(r"(\d+)([smhd])", (s or "").lower())
    if not m:
        return None
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


async def resolve_arg_user(arg):
    if not arg:
        return None
    try:
        uid = int(arg) if arg.lstrip("-").isdigit() else arg
        return await app.get_users(uid)
    except Exception:
        return None


async def cmd_target(message):
    args = (message.text or "").split()[1:]
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user, args
    if args:
        return await resolve_arg_user(args[0]), args[1:]
    return None, []


async def del_recent(chat_id, user_id, limit=50):
    ids = []
    try:
        async for m in app.search_messages(chat_id, from_user=user_id, limit=limit):
            ids.append(m.id)
    except Exception as e:
        print("del_recent xato:", e, flush=True)
    if ids:
        try:
            await app.delete_messages(chat_id, ids)
        except Exception as e:
            print("delete xato:", e, flush=True)


async def modcmd(client, message):
    c = (message.text or "").split()[0].lower().lstrip("/").split("@")[0]
    chat = message.chat
    admin = message.from_user
    try:
        target, extra = await cmd_target(message)
        if not target:
            await message.reply(f"⚠️ Reply qiling yoki /{c} @user|id ko'rsating.")
            return
        if target.id in ADMINS:
            await message.reply(
                "⚠️ Himoyalangan (admin) foydalanuvchiga nisbatan bo'lmaydi."
            )
            return
        if c == "ban":
            reason = " ".join(extra).strip()
            await del_recent(chat.id, target.id, 50)
            await app.ban_chat_member(chat.id, target.id)
            stat_inc("manual_ban")
            await app.send_message(
                chat.id,
                f"🚫 {mention(target)} chetlatildi."
                + (f"\nSabab: {html.escape(reason)}" if reason else ""),
            )
            await logmsg(
                f"🔨 MANUAL BAN: {mention(target)} (id <code>{target.id}</code>) — "
                f"admin {mention(admin)} | {html.escape(chat.title or '')} | sabab: {reason or '-'}"
            )
        elif c == "unban":
            await app.unban_chat_member(chat.id, target.id)
            warns_reset(chat.id, target.id)
            await message.reply(f"✅ {mention(target)} chetlatishdan chiqarildi.")
            await logmsg(f"♻️ UNBAN: {mention(target)} — admin {mention(admin)}")
        elif c == "kick":
            await app.ban_chat_member(chat.id, target.id)
            await app.unban_chat_member(chat.id, target.id)
            await app.send_message(
                chat.id, f"👢 {mention(target)} chiqarildi (qayta kira oladi)."
            )
            await logmsg(
                f"👢 KICK: {mention(target)} — admin {mention(admin)} | {html.escape(chat.title or '')}"
            )
        elif c == "mute":
            dur = parse_duration(extra[0]) if extra else None
            reason = " ".join(extra[1:] if dur else extra).strip()
            human = extra[0] if dur else "1h"
            await app.restrict_chat_member(
                chat.id, target.id, MUTED, until_date=int(time.time()) + (dur or 3600)
            )
            await app.send_message(
                chat.id,
                f"🔇 {mention(target)} {human} jim qilindi."
                + (f"\nSabab: {html.escape(reason)}" if reason else ""),
            )
            await logmsg(
                f"🔇 MUTE {human}: {mention(target)} — admin {mention(admin)} | sabab: {reason or '-'}"
            )
        elif c == "unmute":
            await app.restrict_chat_member(chat.id, target.id, UNMUTED)
            await message.reply(f"🔊 {mention(target)} jimlikdan chiqarildi.")
            await logmsg(f"🔊 UNMUTE: {mention(target)} — admin {mention(admin)}")
        elif c == "warn":
            reason = " ".join(extra).strip()
            cnt = warns_inc(chat.id, target.id)
            limit = int(get("warn_limit"))
            if cnt >= limit:
                warns_reset(chat.id, target.id)
                await app.ban_chat_member(chat.id, target.id)
                await app.send_message(
                    chat.id,
                    f"🚫 {mention(target)} {limit} ogohlantirishdan so'ng chetlatildi.",
                )
                await logmsg(
                    f"🔨 WARN-BAN: {mention(target)} ({limit}/{limit}) — admin {mention(admin)}"
                )
            else:
                await app.send_message(
                    chat.id,
                    f"⚠️ {mention(target)} ogohlantirildi ({cnt}/{limit})."
                    + (f"\nSabab: {html.escape(reason)}" if reason else ""),
                )
                await logmsg(
                    f"⚠️ WARN {cnt}/{limit}: {mention(target)} — admin {mention(admin)} | sabab: {reason or '-'}"
                )
    except Exception as e:
        await message.reply(f"xato: {e}")


# ===================== ANALITIKA =====================
# Faqat metadata yoziladi: chat_id, user_id, vaqt, xabar turi, matn UZUNLIGI.
# Xabar MAZMUNI hech qachon saqlanmaydi. Faqat oldinga (backfill yo'q).
GONE_STATUS = {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}


def msg_type(m) -> str:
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


def day_of(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def ev_log(chat_id, user_id, ts, mtype, mlen):
    c = db()
    c.execute(
        "INSERT INTO events(chat_id,user_id,ts,mtype,mlen) VALUES(?,?,?,?,?)",
        (chat_id, user_id, ts, mtype, mlen),
    )
    c.execute(
        "INSERT INTO daily(chat_id,day,user_id,msgs) VALUES(?,?,?,1) "
        "ON CONFLICT(chat_id,day,user_id) DO UPDATE SET msgs=msgs+1",
        (chat_id, day_of(ts), user_id),
    )
    c.commit()
    c.close()


def analytics_prune(days: int = 90):
    """Xom event'larni 90 kundan keyin o'chiradi (agregat 'daily' doimiy qoladi)."""
    cutoff = int(time.time()) - days * 86400
    c = db()
    c.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
    c.commit()
    c.close()


async def on_activity(client, message):
    """Har bir xabarni metadata sifatida yozadi (admin/whitelist ham — bu faollik)."""
    try:
        u = message.from_user
        if not u or not message.chat:
            return
        ts = int(message.date.timestamp()) if message.date else int(time.time())
        txt = message.text or message.caption or ""
        ev_log(message.chat.id, u.id, ts, msg_type(message), len(txt))
    except Exception as e:
        print("activity xato:", e, flush=True)


def _present(m) -> bool:
    if not m:
        return False
    if m.status in GONE_STATUS:
        return False
    if m.status == ChatMemberStatus.RESTRICTED:
        return bool(getattr(m, "is_member", False))
    return True


async def on_member(client, cmu):
    """A'zo kelishi/ketishini yozadi (ChatMemberUpdated)."""
    try:
        if not cmu.chat or cmu.chat.id not in ENABLED:
            return
        was = _present(cmu.old_chat_member)
        now = _present(cmu.new_chat_member)
        if was == now:
            return
        action = "join" if now else "leave"
        src = cmu.new_chat_member or cmu.old_chat_member
        uid = src.user.id if (src and src.user) else 0
        c = db()
        c.execute(
            "INSERT INTO membership(chat_id,user_id,ts,action) VALUES(?,?,?,?)",
            (cmu.chat.id, uid, int(time.time()), action),
        )
        c.commit()
        c.close()
    except Exception as e:
        print("member xato:", e, flush=True)


def _q(sql, params=()):
    c = db()
    r = c.execute(sql, params).fetchall()
    c.close()
    return r


def _bar(v, mx, width=10) -> str:
    if mx <= 0:
        return ""
    f = int(round(width * v / mx))
    return "█" * f + "░" * (width - f)


async def stats_report(chat_id) -> str:
    now = int(time.time())
    today = day_of(now)
    d7 = day_of(now - 6 * 86400)
    d30 = day_of(now - 29 * 86400)

    def sum_msgs(cond, p):
        return _q(
            f"SELECT COALESCE(SUM(msgs),0) FROM daily WHERE chat_id=?{cond}",
            (chat_id, *p),
        )[0][0]

    m_today = sum_msgs(" AND day=?", (today,))
    m_7 = sum_msgs(" AND day>=?", (d7,))
    m_30 = sum_msgs(" AND day>=?", (d30,))
    m_total = sum_msgs("", ())
    dau = _q(
        "SELECT COUNT(DISTINCT user_id) FROM daily WHERE chat_id=? AND day=?",
        (chat_id, today),
    )[0][0]
    wau = _q(
        "SELECT COUNT(DISTINCT user_id) FROM daily WHERE chat_id=? AND day>=?",
        (chat_id, d7),
    )[0][0]
    mau = _q(
        "SELECT COUNT(DISTINCT user_id) FROM daily WHERE chat_id=? AND day>=?",
        (chat_id, d30),
    )[0][0]

    def memc(action, dt):
        return _q(
            "SELECT COUNT(*) FROM membership WHERE chat_id=? AND action=? AND ts>=?",
            (chat_id, action, now - dt * 86400),
        )[0][0]

    j7, l7 = memc("join", 7), memc("leave", 7)
    j30, l30 = memc("join", 30), memc("leave", 30)
    top = _q(
        "SELECT user_id, SUM(msgs) c FROM daily WHERE chat_id=? AND day>=? "
        "GROUP BY user_id ORDER BY c DESC LIMIT 10",
        (chat_id, d30),
    )
    media = _q(
        "SELECT mtype, COUNT(*) FROM events WHERE chat_id=? AND ts>=? "
        "GROUP BY mtype ORDER BY COUNT(*) DESC",
        (chat_id, now - 30 * 86400),
    )

    names = {}
    ids = [r[0] for r in top]
    if ids:
        try:
            res = await app.get_users(ids)
            for us in res if isinstance(res, list) else [res]:
                names[us.id] = (
                    ("@" + us.username) if us.username else (us.first_name or f"id{us.id}")
                )
        except Exception:
            pass

    L = ["📊 <b>Guruh statistikasi</b>\n"]
    L.append("<b>📨 Xabarlar</b>")
    L.append(f"• Bugun: <b>{m_today}</b>  ·  7 kun: <b>{m_7}</b>")
    L.append(f"• 30 kun: <b>{m_30}</b>  ·  Jami: <b>{m_total}</b>\n")
    L.append("<b>👥 Faol a'zolar</b>")
    L.append(f"• DAU (bugun): <b>{dau}</b>  ·  WAU (7k): <b>{wau}</b>  ·  MAU (30k): <b>{mau}</b>\n")
    L.append("<b>📈 A'zo o'sishi</b>")
    L.append(f"• 7 kun: +{j7} / −{l7}  =  <b>{j7 - l7:+d}</b>")
    L.append(f"• 30 kun: +{j30} / −{l30}  =  <b>{j30 - l30:+d}</b>\n")

    if top:
        mx = top[0][1]
        L.append("<b>🏆 Top faol a'zolar (30 kun)</b>")
        for i, (uid, cnt) in enumerate(top, 1):
            nm = html.escape(names.get(uid, f"id{uid}"))
            medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
            L.append(f"{medal} {nm} — {cnt}  <code>{_bar(cnt, mx)}</code>")
        L.append("")

    if media:
        L.append("<b>🗂 Media taqsimoti (30 kun)</b>")
        L.append(
            "  ".join(f"{t}:{n}" for t, n in media if t != "text")
            or "—"
        )
    return "\n".join(L)


def make_chart(chat_id, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    now = int(time.time())
    days = [day_of(now - (29 - i) * 86400) for i in range(30)]
    dmap = dict(
        _q(
            "SELECT day, SUM(msgs) FROM daily WHERE chat_id=? AND day>=? GROUP BY day",
            (chat_id, days[0]),
        )
    )
    yvals = [dmap.get(d, 0) for d in days]
    hmap = dict(
        _q(
            "SELECT CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INT) h, "
            "COUNT(*) FROM events WHERE chat_id=? AND ts>=? GROUP BY h",
            (chat_id, now - 7 * 86400),
        )
    )
    hvals = [hmap.get(h, 0) for h in range(24)]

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


async def stats_cmd(client, message):
    try:
        txt = await stats_report(message.chat.id)
        tmp = tempfile.mkdtemp(prefix="stats_")
        try:
            cpath = os.path.join(tmp, "stats.png")
            ok = False
            try:
                make_chart(message.chat.id, cpath)
                ok = os.path.exists(cpath)
            except Exception as e:
                print("chart xato:", e, flush=True)
            if ok:
                await app.send_photo(message.chat.id, cpath)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        await message.reply(txt, disable_web_page_preview=True)
    except Exception as e:
        await message.reply(f"stats xato: {e}")


async def main(check=False):
    db_init()
    if not groups_all():
        group_add(TARGET, "(initial)")
    refresh_enabled()
    await app.start()
    me = await app.get_me()
    await load_all_admins()
    if check:
        await logmsg(
            f"✅ [CHECK] ulanish OK | @{me.username} | guruhlar={len(ENABLED)} | "
            f"adminlar={len(ADMINS)}"
        )
        print(
            f"✅ CHECK OK | @{me.username} | guruhlar={len(ENABLED)} | adminlar={len(ADMINS)}"
        )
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
        f"threshold={get('threshold')} | adminlar={len(ADMINS)}"
    )
    print(
        f"✅ ishga tushdi | guruhlar={len(ENABLED)} | adminlar={len(ADMINS)}",
        flush=True,
    )
    await idle()
    await app.stop()


if __name__ == "__main__":
    import sys

    asyncio.run(main(check="--check" in sys.argv))
