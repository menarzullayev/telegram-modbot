import sqlite3
import time
from typing import Any

from telegram_modbot.config import DEFAULTS, LOG_CHANNEL_ID, TARGET_CHAT_ID
from telegram_modbot.infrastructure.paths import DB_PATH
from telegram_modbot.infrastructure.state import ENABLED


# ----------------------- SQLite -----------------------
def db() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    return c


def db_init() -> None:
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS whitelist(uid INTEGER PRIMARY KEY)")
    c.execute("CREATE TABLE IF NOT EXISTS bans(uid INTEGER, uname TEXT, ts INTEGER, reason TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS stats(k TEXT PRIMARY KEY, v INTEGER)")
    c.execute(
        "CREATE TABLE IF NOT EXISTS groups(chat_id INTEGER PRIMARY KEY, "
        "title TEXT, added_ts INTEGER)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS warns(chat_id INTEGER, user_id INTEGER, count INTEGER, "
        "PRIMARY KEY(chat_id, user_id))"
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


def setv(k: str, v: float | str) -> None:
    c = db()
    c.execute("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, float(v)))
    c.commit()
    c.close()


def get_int(k: str) -> int:
    return round(get(k))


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


def set_group(cid: int, k: str, v: float | str) -> None:
    c = db()
    c.execute(
        "INSERT OR REPLACE INTO group_settings(chat_id,k,v) VALUES(?,?,?)",
        (cid, k, float(v)),
    )
    c.commit()
    c.close()


def stat_inc(k: str, n: int = 1) -> None:
    c = db()
    c.execute(
        "INSERT INTO stats(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=v+?",
        (k, n, n),
    )
    c.commit()
    c.close()


def stat_get(k: str) -> int:
    c = db()
    r = c.execute("SELECT v FROM stats WHERE k=?", (k,)).fetchone()
    c.close()
    return int(r[0]) if r else 0


def wl_add(uid: int) -> None:
    c = db()
    c.execute("INSERT OR IGNORE INTO whitelist(uid) VALUES(?)", (uid,))
    c.commit()
    c.close()


def wl_all() -> set[int]:
    c = db()
    r = {x[0] for x in c.execute("SELECT uid FROM whitelist")}
    c.close()
    return r


def groups_all() -> set[int]:
    c = db()
    r = {x[0] for x in c.execute("SELECT chat_id FROM groups")}
    c.close()
    return r


def groups_detail() -> list[tuple[int, str]]:
    c = db()
    r = c.execute("SELECT chat_id, title FROM groups").fetchall()
    c.close()
    return r


def group_add(cid: int, title: str) -> None:
    c = db()
    c.execute(
        "INSERT OR REPLACE INTO groups(chat_id, title, added_ts) VALUES(?,?,?)",
        (cid, title, int(time.time())),
    )
    c.commit()
    c.close()


def group_del(cid: int) -> None:
    c = db()
    c.execute("DELETE FROM groups WHERE chat_id=?", (cid,))
    c.commit()
    c.close()


def refresh_enabled() -> None:
    ENABLED.clear()
    ENABLED.update(groups_all())


def warns_inc(chat_id: int, user_id: int) -> int:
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
    return int(r[0]) if r else 1


def warns_reset(chat_id: int, user_id: int) -> None:
    c = db()
    c.execute("DELETE FROM warns WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    c.commit()
    c.close()


def day_of(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def ev_log(chat_id: int, user_id: int, ts: int, mtype: str, mlen: int) -> None:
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


def analytics_prune(days: int = 90) -> None:
    """Xom event'larni 90 kundan keyin o'chiradi (agregat 'daily' doimiy qoladi)."""
    cutoff = int(time.time()) - days * 86400
    c = db()
    c.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
    c.commit()
    c.close()


def _q(sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    c = db()
    r = c.execute(sql, params).fetchall()
    c.close()
    return r
