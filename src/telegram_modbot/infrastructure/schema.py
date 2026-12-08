"""Database schema (0008.45): the tables, shared by the bot and by Alembic.

No Telegram configuration is imported here, so `alembic upgrade` runs without bot settings.
"""

import os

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
)

from telegram_modbot.infrastructure.paths import DB_PATH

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


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or f"sqlite+aiosqlite:///{DB_PATH}"
