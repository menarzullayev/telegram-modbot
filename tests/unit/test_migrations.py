"""Alembic migrations (0008.45): an existing sqlite3-era database keeps its data, and the migration
round trip works on whatever engine DATABASE_URL names (db-matrix: SQLite, PostgreSQL, MySQL)."""

import asyncio
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from telegram_modbot.infrastructure import database, schema

ROOT = Path(__file__).resolve().parents[2]

# The schema the sqlite3 code (main branch before 0008.45) created, verbatim.
LEGACY_DDL = [
    "CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v REAL)",
    "CREATE TABLE IF NOT EXISTS whitelist(uid INTEGER PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS bans(uid INTEGER, uname TEXT, ts INTEGER, reason TEXT)",
    "CREATE TABLE IF NOT EXISTS stats(k TEXT PRIMARY KEY, v INTEGER)",
    "CREATE TABLE IF NOT EXISTS groups(chat_id INTEGER PRIMARY KEY, title TEXT, added_ts INTEGER)",
    "CREATE TABLE IF NOT EXISTS warns(chat_id INTEGER, user_id INTEGER, count INTEGER, "
    "PRIMARY KEY(chat_id, user_id))",
    "CREATE TABLE IF NOT EXISTS events(chat_id INTEGER, user_id INTEGER, ts INTEGER, "
    "mtype TEXT, mlen INTEGER)",
    "CREATE INDEX IF NOT EXISTS ix_events ON events(chat_id, ts)",
    "CREATE TABLE IF NOT EXISTS daily(chat_id INTEGER, day TEXT, user_id INTEGER, msgs INTEGER, "
    "PRIMARY KEY(chat_id, day, user_id))",
    "CREATE TABLE IF NOT EXISTS membership(chat_id INTEGER, user_id INTEGER, ts INTEGER, "
    "action TEXT)",
    "CREATE INDEX IF NOT EXISTS ix_membership ON membership(chat_id, ts)",
    "CREATE TABLE IF NOT EXISTS group_settings(chat_id INTEGER, k TEXT, v REAL, "
    "PRIMARY KEY(chat_id,k))",
    "CREATE TABLE IF NOT EXISTS scam_messages(chat_id INTEGER, user_id INTEGER, ts INTEGER, "
    "fp TEXT)",
]


@pytest.fixture
def alembic_cfg() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    return cfg


@pytest.fixture
def url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    value = os.environ.get("DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", value)
    database.reset_engines()
    yield value
    database.reset_engines()


def _sqlite_path(url: str) -> str:
    return url.removeprefix("sqlite+aiosqlite:///")


def _schema(con: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    tables = [
        r[0]
        for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        if not r[0].startswith("sqlite_") and r[0] != "alembic_version"
    ]
    # notnull is not compared: SQLAlchemy declares key columns NOT NULL; old rows had no NULL keys.
    return {t: [(c[1], c[2], c[5]) for c in con.execute(f"PRAGMA table_info({t})")] for t in tables}


def test_existing_sqlite3_database_keeps_rows_and_schema(
    tmp_path: Path, alembic_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only the SQLite file is built here; the other engines start empty in the db-matrix.
    old = tmp_path / "moderation.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{old}")
    database.reset_engines()
    con = sqlite3.connect(old)
    for statement in LEGACY_DDL:
        con.execute(statement)
    con.execute("INSERT INTO settings(k,v) VALUES('threshold', 0.77)")
    con.execute("INSERT INTO groups(chat_id,title,added_ts) VALUES(-1001,'kept',1)")
    con.execute("INSERT INTO whitelist(uid) VALUES(42)")
    con.execute("INSERT INTO warns(chat_id,user_id,count) VALUES(-1001,5,2)")
    con.execute("INSERT INTO events(chat_id,user_id,ts,mtype,mlen) VALUES(-1001,5,1,'text',3)")
    con.execute("INSERT INTO daily(chat_id,day,user_id,msgs) VALUES(-1001,'2026-01-01',5,7)")
    con.commit()
    legacy_schema = _schema(con)
    con.close()

    command.upgrade(alembic_cfg, "head")

    con = sqlite3.connect(old)
    assert _schema(con) == legacy_schema
    assert con.execute("SELECT v FROM settings WHERE k='threshold'").fetchone() == (0.77,)
    assert con.execute("SELECT title FROM groups WHERE chat_id=-1001").fetchone() == ("kept",)
    assert con.execute("SELECT uid FROM whitelist").fetchall() == [(42,)]
    assert con.execute("SELECT count FROM warns").fetchone() == (2,)
    assert con.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)
    assert con.execute("SELECT msgs FROM daily").fetchone() == (7,)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0001",)
    con.close()

    async def later_startup() -> float:
        await database.db_init()
        return await database.get("threshold")

    try:
        assert asyncio.run(later_startup()) == pytest.approx(0.77)
    finally:
        database.reset_engines()


def test_migration_round_trip_on_configured_engine(alembic_cfg: Config, url: str) -> None:
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")

    async def table_names() -> set[str]:
        async with database._engine().connect() as conn:
            from sqlalchemy import inspect

            return set(await conn.run_sync(lambda c: inspect(c).get_table_names()))

    names = asyncio.run(table_names())
    assert set(schema.metadata.tables) <= names
