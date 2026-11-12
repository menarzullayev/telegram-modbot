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
import hashlib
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
# Temp kiritish joyi dinamik (TMP_DIR env).
TMP_DIR = os.getenv("TMP_DIR", "/tmp")
tempfile.tempdir = TMP_DIR
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")
# =======================================================================

from config import (
    API_ID,
    API_HASH,
    SESSION_STRING,
    DEFAULTS,
    EXPLICIT,
    NUDENET_ONNX_PATH,
    TARGET_CHAT_ID,
    LOG_CHANNEL_ID,
)

# ==================== Scammer (text/link) pipeline ====================
# CTO: Weighted score (global), ban high-confidence (0.65+), 3x/10m -> ban.
SCAM_BAN_THRESHOLD = 0.65
SCAM_SUSPICIOUS_THRESHOLD = 0.50
SCAM_REPEAT_COUNT = 3
SCAM_REPEAT_WINDOW_SEC = 10 * 60
SCAM_REPEAT_MIN_CHARS = 10  # "10 belgidan kam bo'lmagan"

# Weighted features (default, CTO recommendation).
SCAM_WEIGHTS = {
    # known-bad domen/URL topilsa
    "bad_domain": 0.50,
    # DM / "pishi v ls" kabi chaqiriqlar
    "dm_ls": 0.20,
    # gambling / yutqazish/выиграл
    "gambling": 0.30,
    # 18+/17+ hint
    "18plus_hint": 0.25,
    # курьер/доставка/поиск
    "delivery": 0.20,
}

# Hozirgi @scammer namunalaridan (global "known-bad").
_SCAM_BAD_DOMAIN_PATTERNS = [
    # baccarat.great-site.net
    re.compile(r"(?i)\bbaccarat\.great-site\.net\b"),
    # great-site.net umumiy
    re.compile(r"(?i)\bgreat-site\.net\b"),
    # t.me/tonplay
    re.compile(r"(?i)\bt\.me/tonplay\b"),
]

_SCAM_DM_PATTERNS = [
    re.compile(r"(?i)\bпиши\s*в\s*лс\b"),
    re.compile(r"(?i)\bпиши\s*в\s*личк(у|е)\b"),
    re.compile(r"(?i)\bв\s*лс\b"),
    re.compile(r"(?i)\bв\s*личку\b"),
    re.compile(r"(?i)\bз(а)?п(и)?ш(и|ите)\s*в\s*лс\b"),
]

_SCAM_18PLUS_PATTERNS = [
    re.compile(r"(?i)\b(18\+|17\+)\b"),
    re.compile(r"(?i)\b18\s*г\.\b"),  # noaniq, lekin ba'zan "От 18+" kabi bo'ladi
    re.compile(r"(?i)\bporn(o|о)?\b"),
    re.compile(r"(?i)\bnsfw\b"),
]

_SCAM_GAMBLING_PATTERNS = [
    re.compile(r"(?i)\bbaccarat\b"),
    re.compile(r"(?i)\bлотере(я|и)\b"),
    re.compile(r"(?i)\bвыиграл(и|/)?\b"),
    re.compile(r"(?i)\bвыигра(л|ла|ем)\b"),
    re.compile(r"(?i)\b250\s*k\b", re.IGNORECASE),
    re.compile(r"(?i)\bиграю\s*туг\b"),
]

_SCAM_DELIVERY_PATTERNS = [
    re.compile(r"(?i)\bкурьер(ы|а|ов|ов)?\b"),
    re.compile(r"(?i)\bдостав(ка|ить|ки)\b"),
    re.compile(r"(?i)\bпoиcк\b"),
    re.compile(r"(?i)\bпоис(к|кa|кi)\b"),
    re.compile(r"(?i)\bперевез(ти|ем|ем)\b"),
    re.compile(r"(?i)\bпереезд\b"),
]


def _extract_text_for_scam(msg) -> str:
    # Tekst bo'lmasa caption ham bo'lishi mumkin.
    return (msg.text or msg.caption or "").strip()


def _extract_links_blob(text: str) -> str:
    # Skor uchun: oddiy regex bilan topib, barchasini bitta blob qilib qaytaramiz.
    urls = re.findall(r"(https?://\S+|www\.\S+)", text or "", flags=re.IGNORECASE)
    return " ".join(urls)


def _fingerprint(text: str, max_len: int = 120) -> str:
    t = (text or "").lower()
    # Url/linklarni olib tashlaymiz, raqamlar/bo'shliqlarni umumiylashtiramiz.
    t = re.sub(r"https?://\S+|www\.\S+", "", t)
    t = re.sub(r"\d+", "#", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = t[:max_len]
    return hashlib.sha1(t.encode("utf-8", errors="ignore")).hexdigest()


def scam_score_and_hits(text: str) -> tuple[float, list[str]]:
    hits: list[str] = []
    s = 0.0

    if not text:
        return 0.0, hits

    links_blob = _extract_links_blob(text)
    all_blob = text + " " + links_blob

    # bad_domain
    for p in _SCAM_BAD_DOMAIN_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["bad_domain"]
            hits.append("bad_domain")
            break

    # dm_ls
    for p in _SCAM_DM_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["dm_ls"]
            hits.append("dm_ls")
            break

    # 18plus / adult hint
    for p in _SCAM_18PLUS_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["18plus_hint"]
            hits.append("18plus_hint")
            break

    # gambling
    for p in _SCAM_GAMBLING_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["gambling"]
            hits.append("gambling")
            break

    # delivery
    for p in _SCAM_DELIVERY_PATTERNS:
        if p.search(all_blob):
            s += SCAM_WEIGHTS["delivery"]
            hits.append("delivery")
            break

    return s, hits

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

    # Initial bootstrap uchun (to'liq dinamikda keyin DB boshqaradi).
    # Agar env bo'sh bo'lsa, existing DB qiymatlarini qoldiramiz.
    if TARGET_CHAT_ID:
        c.execute(
            "INSERT OR IGNORE INTO settings(k,v) VALUES(?,?)",
            ("target_chat_id", float(int(TARGET_CHAT_ID))),
        )
    if LOG_CHANNEL_ID:
        c.execute(
            "INSERT OR IGNORE INTO settings(k,v) VALUES(?,?)",
            ("log_channel_id", float(int(LOG_CHANNEL_ID))),
        )

    # Guruh bo'yicha dinamik sozlamalar (threshold va h.k.)
    c.execute(
        "CREATE TABLE IF NOT EXISTS group_settings("
        "chat_id INTEGER, k TEXT, v REAL, PRIMARY KEY(chat_id,k))"
    )

    # Scammer anti-spam: o‘xshash matn fingerprint (fp) bo‘yicha 10m ichida son.
    c.execute(
        "CREATE TABLE IF NOT EXISTS scam_messages("
        "chat_id INTEGER, user_id INTEGER, ts INTEGER, fp TEXT)"
    )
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


def get_int(k: str) -> int:
    return int(round(get(k)))


def get_group(cid: int, k: str) -> float:
    c = db()
    r = c.execute(
        "SELECT v FROM group_settings WHERE chat_id=? AND k=?",
        (cid, k),
    ).fetchone()
    c.close()
    # DEFAULTS yo‘q bo‘lsa, qiymat bermaymiz.
    if r:
        return float(r[0])
    return float(DEFAULTS[k])


def set_group(cid: int, k: str, v):
    c = db()
    c.execute(
        "INSERT OR REPLACE INTO group_settings(chat_id,k,v) VALUES(?,?,?)",
        (cid, k, float(v)),
    )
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
def score_image(path, cid: int):
    dets = detector().detect(path) or []

    def cl(d):
        return d.get("class") or d.get("label") or ""

    def sc(d):
        return float(d.get("score", 0.0))

    expl = [d for d in dets if cl(d) in EXPLICIT]
    s = max([sc(d) for d in expl], default=0.0)
    thr = get_group(cid, "threshold")
    labels = sorted({cl(d) for d in expl if sc(d) >= thr})
    return s, labels


def score_video(path, frames, cid: int):
    tmp = tempfile.mkdtemp(prefix="mod_")
    try:
        subprocess.run(
            [
                "ffmpeg",
                # ffmpeg ikkilik nomi deploy muhitiga qarab o'zgarishi mumkin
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
            s, lbl = score_image(f, cid)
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
        await app.send_message(get_int("log_channel_id"), text, disable_web_page_preview=True)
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
    await act_ban_custom(
        message,
        u,
        detail=detail,
        chat_text=f"🚫 {mention(u)} 18+ NSFW kontent aniqlandi! Xabar o‘chirildi va ban qilindi.",
    )


async def act_ban_custom(message, u, detail: str, chat_text: str):
    """Ban qilish uchun umumiy funksiya (NSFW/scam uchun)."""
    try:
        try:
            await message.delete()
        except Exception:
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
        await app.send_message(message.chat.id, chat_text)
        await logmsg(
            f"🔴 BAN: {mention(u)} (id <code>{u.id}</code>)\n{detail}"
        )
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


async def act_scam_suspicious(message, u, scam_score: float, hits: list[str]):
    stat_inc("suspicious")
    try:
        await message.delete()
    except Exception:
        pass
    await logmsg(
        f"🟠 SHUBHALI SCAM (skor {scam_score:.2f}) hits={hits} — xabar o‘chirildi, BAN YO‘Q. "
        f"{mention(u)} (id <code>{u.id}</code>)."
    )


async def act_scam_repeat_warn(
    message,
    u,
    scam_score: float,
    hits: list[str],
    reason: str,
):
    """Bir xil scam xabarini qayta-qayta yuborgan uchun ogohlantirish."""
    stat_inc("suspicious")
    try:
        await message.delete()
    except Exception:
        pass
    await app.send_message(
        message.chat.id,
        f"⚠️ {mention(u)} bir xil shubhali xabarni takrorlamang. Ogohlantirildingiz."
        f" (reason: {reason})",
    )
    await logmsg(
        f"🟡 SCAM-REPEAT WARN (skor {scam_score:.2f}) hits={hits} reason={reason} "
        f"{mention(u)} (id <code>{u.id}</code>)."
    )


# ----------------------- Xabar tinglovchi -----------------------
async def on_message(client, message):
    try:
        cid = message.chat.id if message.chat else None
        u = message.from_user
        if not u:
            return
        if cid is None:
            return
        if u.id in ADMINS or u.id in wl_all():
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

            c = db()
            now = int(time.time())
            window_ts = now - SCAM_REPEAT_WINDOW_SEC
            c.execute(
                "INSERT INTO scam_messages(chat_id,user_id,ts,fp) VALUES(?,?,?,?)",
                (cid, u.id, now, scam_fp),
            )
            rep = c.execute(
                "SELECT COUNT(*) FROM scam_messages WHERE chat_id=? AND user_id=? AND fp=? AND ts>=?",
                (cid, u.id, scam_fp, window_ts),
            ).fetchone()[0]
            c.commit()
            c.close()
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
        nsfw_labels = []
        nsfw_is_video = False

        if is_media:
            check_video = int(get_group(cid, "check_video"))
            threshold = float(get_group(cid, "threshold"))
            suspicious_low = float(get_group(cid, "suspicious_low"))
            frames = int(get_group(cid, "video_frames"))

            if not (not is_video or check_video):
                nsfw_action = 0
            else:
                tmp = tempfile.mkdtemp(prefix="modmsg_")
                try:
                    path = await message.download(file_name=os.path.join(tmp, "m"))
                    if not path:
                        return
                    stat_inc("scanned")
                    if is_video:
                        nsfw_score, nsfw_labels = score_video(path, frames, cid)
                        nsfw_is_video = True
                    else:
                        nsfw_score, nsfw_labels = score_image(path, cid)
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
                detail = (
                    f"NSFW {kind} | skor {nsfw_score:.2f} | "
                    f"{', '.join(nsfw_labels) or '-'}"
                )
                if scam_action == 2:
                    detail += f"\nSCAM: score={scam_score:.2f} hits={scam_hits} reason={scam_reason}"
                await act_ban_custom(
                    message,
                    u,
                    detail=detail,
                    chat_text=f"🚫 {mention(u)} 18+ NSFW kontent aniqlandi! Xabar o‘chirildi va ban qilindi.",
                )
            else:
                # Scammer ban matni
                detail = (
                    f"SCAM: score={scam_score:.2f} hits={scam_hits} reason={scam_reason}"
                )
                await act_ban_custom(
                    message,
                    u,
                    detail=detail,
                    chat_text=f"🚫 {mention(u)} shubhali scam kontent aniqlangani uchun xabar o‘chirildi va ban qilindi.",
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
        cid = message.chat.id if message.chat else None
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
            set_group(cid, "threshold", max(0.0, min(1.0, float(arg))))
            await message.reply(f"✅ threshold({cid}) = {get_group(cid,'threshold')}")
        elif c == "suspicious_low" and arg:
            set_group(cid, "suspicious_low", max(0.0, min(1.0, float(arg))))
            await message.reply(
                f"✅ suspicious_low({cid}) = {get_group(cid,'suspicious_low')}"
            )
        elif c == "frames" and arg:
            set_group(cid, "video_frames", int(arg))
            await message.reply(
                f"✅ video_frames({cid}) = {int(get_group(cid,'video_frames'))}"
            )
        elif c == "video" and arg:
            set_group(cid, "check_video", 1 if arg.lower() == "on" else 0)
            await message.reply(f"✅ check_video({cid}) = {arg.lower()}")
        elif c == "warn_limit" and arg:
            set_group(cid, "warn_limit", int(arg))
            await message.reply(
                f"✅ warn_limit({cid}) = {int(get_group(cid,'warn_limit'))}"
            )
        elif c == "whitelist" and arg:
            wl_add(int(arg))
            await message.reply(f"✅ whitelist + {arg}")
        elif c == "modstats":
            await message.reply(
                f"📊 Statistika:\nscanned: {stat_get('scanned')}\nbanned: {stat_get('banned')}\n"
                f"manual_ban: {stat_get('manual_ban')}\n"
                f"suspicious: {stat_get('suspicious')}\n"
                f"— threshold={get_group(cid,'threshold')} frames={int(get_group(cid,'video_frames'))} "
                f"video={int(get_group(cid,'check_video'))}"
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
    "suspicious_low",
    "frames",
    "video",
    "warn_limit",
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
            limit = int(get_group(chat.id, "warn_limit"))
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
        group_add(get_int("target_chat_id"), "(initial)")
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
