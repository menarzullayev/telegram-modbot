"""Database layer (0008.43, 0008.45): SQLAlchemy 2 async on SQLite, PostgreSQL and MySQL.

URL: DATABASE_URL; without it the bot uses its SQLite file (MOD_DB). Tables are declared once here;
Alembic (alembic/) creates the same schema. Engines are cached per URL.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    REAL,
    BigInteger,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    delete,
    func,
    select,
    text,
)
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from telegram_modbot.config import DEFAULTS, LOG_CHANNEL_ID, TARGET_CHAT_ID
from telegram_modbot.infrastructure.paths import DB_PATH
from telegram_modbot.infrastructure.state import ENABLED

# Telegram ids need 64 bits on PostgreSQL/MySQL; SQLite's INTEGER already is 64-bit, so the
# SQLite DDL stays exactly the old `INTEGER`.
_ID = BigInteger().with_variant(Integer(), "sqlite")
_REAL = Float().with_variant(REAL(), "sqlite")
_KEY = String(255).with_variant(Text(), "sqlite")  # MySQL cannot index TEXT without a length
_DAY = String(10).with_variant(Text(), "sqlite")

metadata = MetaData()


settings = Table(
    "settings",
    metadata,
    Column("k", _KEY, primary_key=True, autoincrement=False),
    Column("v", _REAL),
)
whitelist = Table("whitelist", metadata, Column("uid", _ID, primary_key=True, autoincrement=False))
bans = Table(
    "bans",
    metadata,
    Column("uid", _ID),
    Column("uname", Text),
    Column("ts", Integer),
    Column("reason", Text),
)
stats = Table(
    "stats",
    metadata,
    Column("k", _KEY, primary_key=True, autoincrement=False),
    Column("v", Integer),
)
groups = Table(
    "groups",
    metadata,
    Column("chat_id", _ID, primary_key=True, autoincrement=False),
    Column("title", Text),
    Column("added_ts", Integer),
)
warns = Table(
    "warns",
    metadata,
    Column("chat_id", _ID, primary_key=True, autoincrement=False),
    Column("user_id", _ID, primary_key=True, autoincrement=False),
    Column("count", Integer),
)
events = Table(
    "events",
    metadata,
    Column("chat_id", _ID),
    Column("user_id", _ID),
    Column("ts", Integer),
    Column("mtype", Text),
    Column("mlen", Integer),
    Index("ix_events", "chat_id", "ts"),
)
daily = Table(
    "daily",
    metadata,
    Column("chat_id", _ID, primary_key=True, autoincrement=False),
    Column("day", _DAY, primary_key=True, autoincrement=False),
    Column("user_id", _ID, primary_key=True, autoincrement=False),
    Column("msgs", Integer),
)
membership = Table(
    "membership",
    metadata,
    Column("chat_id", _ID),
    Column("user_id", _ID),
    Column("ts", Integer),
    Column("action", Text),
    Index("ix_membership", "chat_id", "ts"),
)
group_settings = Table(
    "group_settings",
    metadata,
    Column("chat_id", _ID, primary_key=True, autoincrement=False),
    Column("k", _KEY, primary_key=True, autoincrement=False),
    Column("v", _REAL),
)
scam_messages = Table(
    "scam_messages",
    metadata,
    Column("chat_id", _ID),
    Column("user_id", _ID),
    Column("ts", Integer),
    Column("fp", Text),
)


# ----------------------- Engine -----------------------
_ENGINES: dict[str, AsyncEngine] = {}


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or f"sqlite+aiosqlite:///{DB_PATH}"


def _engine() -> AsyncEngine:
    url = database_url()
    engine = _ENGINES.get(url)
    if engine is None:
        engine = create_async_engine(url)
        _ENGINES[url] = engine
    return engine


def reset_engines() -> None:
    """Forget cached engines (tests switch URL and event loop). Connections are dropped unclosed."""
    for engine in _ENGINES.values():
        engine.sync_engine.dispose(close=False)
    _ENGINES.clear()


async def ping() -> bool:
    try:
        async with _engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        return False
    return True


async def run_select(stmt: Any) -> list[tuple[Any, ...]]:
    async with _engine().connect() as conn:
        return [tuple(r) for r in (await conn.execute(stmt)).all()]


# ----------------------- Portable upsert -----------------------
def _upsert(
    conn: AsyncConnection,
    table: Table,
    values: dict[str, Any],
    keys: Sequence[str],
    *,
    action: str,
    add: str = "",
) -> Any:
    """One statement per dialect.

    action "ignore":  INSERT OR IGNORE; "replace": INSERT OR REPLACE (all non-key columns);
    "add": insert values, on conflict add values[add] to the stored column.
    MySQL "ignore" uses INSERT IGNORE, which also skips other row errors (shortcut: accepted for
    the three settings/whitelist/warn tables, none of which has FK constraints).
    """
    name = conn.dialect.name
    others = [c for c in values if c not in keys]
    if name in ("mysql", "mariadb"):
        my = mysql.insert(table).values(values)
        if action == "ignore":
            return my.prefix_with("IGNORE")
        if action == "replace":
            return my.on_duplicate_key_update({c: my.inserted[c] for c in others})
        return my.on_duplicate_key_update({add: table.c[add] + values[add]})
    if name == "sqlite":
        lite = sqlite.insert(table).values(values)
        if action == "ignore":
            return lite.on_conflict_do_nothing(index_elements=list(keys))
        if action == "replace":
            return lite.on_conflict_do_update(
                index_elements=list(keys), set_={c: lite.excluded[c] for c in others}
            )
        return lite.on_conflict_do_update(
            index_elements=list(keys), set_={add: table.c[add] + values[add]}
        )
    if name == "postgresql":
        pg = postgresql.insert(table).values(values)
        if action == "ignore":
            return pg.on_conflict_do_nothing(index_elements=list(keys))
        if action == "replace":
            return pg.on_conflict_do_update(
                index_elements=list(keys), set_={c: pg.excluded[c] for c in others}
            )
        return pg.on_conflict_do_update(
            index_elements=list(keys), set_={add: table.c[add] + values[add]}
        )
    raise RuntimeError(f"unsupported database dialect: {name}")


# ----------------------- API -----------------------
async def db_init() -> None:
    """Create missing tables and indexes (existing data stays), then seed defaults."""
    async with _engine().begin() as conn:
        await conn.run_sync(metadata.create_all)
        for k, v in DEFAULTS.items():
            await conn.execute(
                _upsert(conn, settings, {"k": k, "v": float(v)}, ("k",), action="ignore")
            )
        # Initial bootstrap uchun (to'liq dinamikda keyin DB boshqaradi).
        # Agar env bo'sh bo'lsa, existing DB qiymatlarini qoldiramiz.
        if TARGET_CHAT_ID:
            values = {"k": "target_chat_id", "v": float(int(TARGET_CHAT_ID))}
            await conn.execute(_upsert(conn, settings, values, ("k",), action="ignore"))
        if LOG_CHANNEL_ID:
            values = {"k": "log_channel_id", "v": float(int(LOG_CHANNEL_ID))}
            await conn.execute(_upsert(conn, settings, values, ("k",), action="ignore"))


async def get(k: str) -> float:
    async with _engine().connect() as conn:
        r = (await conn.execute(select(settings.c.v).where(settings.c.k == k))).first()
    return float(r[0]) if r else float(DEFAULTS[k])


async def setv(k: str, v: float | str) -> None:
    async with _engine().begin() as conn:
        values = {"k": k, "v": float(v)}
        await conn.execute(_upsert(conn, settings, values, ("k",), action="replace"))


async def get_int(k: str) -> int:
    return round(await get(k))


async def get_group(cid: int, k: str) -> float:
    async with _engine().connect() as conn:
        r = (
            await conn.execute(
                select(group_settings.c.v).where(
                    group_settings.c.chat_id == cid, group_settings.c.k == k
                )
            )
        ).first()
    # DEFAULTS yo‘q bo‘lsa, qiymat bermaymiz.
    if r:
        return float(r[0])
    return float(DEFAULTS[k])


async def set_group(cid: int, k: str, v: float | str) -> None:
    async with _engine().begin() as conn:
        values = {"chat_id": cid, "k": k, "v": float(v)}
        await conn.execute(
            _upsert(conn, group_settings, values, ("chat_id", "k"), action="replace")
        )


async def stat_inc(k: str, n: int = 1) -> None:
    async with _engine().begin() as conn:
        await conn.execute(_upsert(conn, stats, {"k": k, "v": n}, ("k",), action="add", add="v"))


async def stat_get(k: str) -> int:
    async with _engine().connect() as conn:
        r = (await conn.execute(select(stats.c.v).where(stats.c.k == k))).first()
    return int(r[0]) if r else 0


async def wl_add(uid: int) -> None:
    async with _engine().begin() as conn:
        await conn.execute(_upsert(conn, whitelist, {"uid": uid}, ("uid",), action="ignore"))


async def wl_all() -> set[int]:
    return {r[0] for r in await run_select(select(whitelist.c.uid))}


async def groups_all() -> set[int]:
    return {r[0] for r in await run_select(select(groups.c.chat_id))}


async def groups_detail() -> list[tuple[int, str]]:
    return [(r[0], r[1]) for r in await run_select(select(groups.c.chat_id, groups.c.title))]


async def group_add(cid: int, title: str) -> None:
    async with _engine().begin() as conn:
        values = {"chat_id": cid, "title": title, "added_ts": int(time.time())}
        await conn.execute(_upsert(conn, groups, values, ("chat_id",), action="replace"))


async def group_del(cid: int) -> None:
    async with _engine().begin() as conn:
        await conn.execute(delete(groups).where(groups.c.chat_id == cid))


async def refresh_enabled() -> None:
    ENABLED.clear()
    ENABLED.update(await groups_all())


async def warns_inc(chat_id: int, user_id: int) -> int:
    async with _engine().begin() as conn:
        values = {"chat_id": chat_id, "user_id": user_id, "count": 1}
        await conn.execute(
            _upsert(conn, warns, values, ("chat_id", "user_id"), action="add", add="count")
        )
        r = (
            await conn.execute(
                select(warns.c.count).where(warns.c.chat_id == chat_id, warns.c.user_id == user_id)
            )
        ).first()
    return int(r[0]) if r else 1


async def warns_reset(chat_id: int, user_id: int) -> None:
    async with _engine().begin() as conn:
        await conn.execute(
            delete(warns).where(warns.c.chat_id == chat_id, warns.c.user_id == user_id)
        )


def day_of(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


async def ev_log(chat_id: int, user_id: int, ts: int, mtype: str, mlen: int) -> None:
    async with _engine().begin() as conn:
        await conn.execute(
            events.insert().values(chat_id=chat_id, user_id=user_id, ts=ts, mtype=mtype, mlen=mlen)
        )
        values = {"chat_id": chat_id, "day": day_of(ts), "user_id": user_id, "msgs": 1}
        keys = ("chat_id", "day", "user_id")
        await conn.execute(_upsert(conn, daily, values, keys, action="add", add="msgs"))


async def event_hours(chat_id: int, since: int) -> Counter[int]:
    """Local hour of each event since `since`. Counted in Python: strftime is SQLite-only."""
    # shortcut: rows fetched and counted in Python, fine for 7 days of one group; upgrade to
    # EXTRACT on PostgreSQL/MySQL if the event table gets large.
    rows = await run_select(
        select(events.c.ts).where(events.c.chat_id == chat_id, events.c.ts >= since)
    )
    return Counter(time.localtime(r[0]).tm_hour for r in rows)


async def scam_seen(chat_id: int, user_id: int, ts: int, fp: str, window_ts: int) -> int:
    """Record a scam-looking message; return how many share its fingerprint in the window."""
    async with _engine().begin() as conn:
        values = {"chat_id": chat_id, "user_id": user_id, "ts": ts, "fp": fp}
        await conn.execute(scam_messages.insert().values(**values))
        r = (
            await conn.execute(
                select(func.count())
                .select_from(scam_messages)
                .where(
                    scam_messages.c.chat_id == chat_id,
                    scam_messages.c.user_id == user_id,
                    scam_messages.c.fp == fp,
                    scam_messages.c.ts >= window_ts,
                )
            )
        ).first()
    return int(r[0]) if r else 0


async def membership_add(chat_id: int, user_id: int, ts: int, action: str) -> None:
    async with _engine().begin() as conn:
        values = {"chat_id": chat_id, "user_id": user_id, "ts": ts, "action": action}
        await conn.execute(membership.insert().values(**values))


async def add_ban(uid: int, uname: str, ts: int, reason: str) -> None:
    async with _engine().begin() as conn:
        values = {"uid": uid, "uname": uname, "ts": ts, "reason": reason}
        await conn.execute(bans.insert().values(**values))


async def analytics_prune(days: int = 90) -> None:
    """Xom event'larni 90 kundan keyin o'chiradi (agregat 'daily' doimiy qoladi)."""
    cutoff = int(time.time()) - days * 86400
    async with _engine().begin() as conn:
        await conn.execute(delete(events).where(events.c.ts < cutoff))
