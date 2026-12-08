"""Characterization of infrastructure/database.py before and after the SQLAlchemy move (0008.45).

The first version of this file ran against the sqlite3 code and passed there unchanged (commit
9e70f23). After the move every call is awaited (same assertions). The database comes from
DATABASE_URL, so the db-matrix runs the same tests on PostgreSQL, MySQL and SQLite. Without it the
tests use a throwaway SQLite file; the live moderation.db is never opened.
"""

import asyncio
import functools
import os
import time
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import inspect, select

from telegram_modbot.config import DEFAULTS
from telegram_modbot.infrastructure import database
from telegram_modbot.infrastructure.state import ENABLED


async def _reset_schema() -> None:
    async with database._engine().begin() as conn:
        await conn.run_sync(database.metadata.drop_all)
    await database.db_init()


@pytest.fixture
def moddb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    url = os.environ.get("DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path / 'throwaway.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    ENABLED.clear()
    database.reset_engines()
    asyncio.run(_reset_schema())
    database.reset_engines()
    yield url
    ENABLED.clear()
    database.reset_engines()


def _sync(fn: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    """Run an async test body on a fresh loop; engines are bound to that loop, so drop them."""

    @functools.wraps(fn)
    def wrapper(moddb: str) -> None:
        try:
            asyncio.run(fn(moddb))
        finally:
            database.reset_engines()

    return wrapper


async def _rows(stmt: Any) -> list[tuple[Any, ...]]:
    return await database.run_select(stmt)


@_sync
async def test_init_creates_every_table_and_seeds_defaults(moddb: str) -> None:
    async with database._engine().connect() as conn:
        names = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    expected = {
        "settings", "whitelist", "bans", "stats", "groups", "warns",
        "events", "daily", "membership", "group_settings", "scam_messages",
    }  # fmt: skip
    assert expected <= names
    for key, value in DEFAULTS.items():
        assert await database.get(key) == pytest.approx(float(value))


@_sync
async def test_init_is_idempotent_and_keeps_changed_values(moddb: str) -> None:
    await database.setv("threshold", 0.9)
    await database.db_init()
    assert await database.get("threshold") == pytest.approx(0.9)


@_sync
async def test_get_unknown_key_falls_back_to_defaults(moddb: str) -> None:
    assert await database.get("video_frames") == float(DEFAULTS["video_frames"])


@_sync
async def test_setv_replaces_and_get_int_rounds(moddb: str) -> None:
    await database.setv("video_frames", "7.6")
    assert await database.get("video_frames") == 7.6
    assert await database.get_int("video_frames") == 8
    await database.setv("video_frames", 3)
    assert await database.get_int("video_frames") == 3


@_sync
async def test_group_setting_falls_back_then_stores_per_chat(moddb: str) -> None:
    key = "threshold"
    assert await database.get_group(-100, key) == float(DEFAULTS[key])
    await database.set_group(-100, key, 0.6)
    await database.set_group(-200, key, 0.7)
    assert await database.get_group(-100, key) == pytest.approx(0.6)
    assert await database.get_group(-200, key) == pytest.approx(0.7)
    assert await database.get_group(-300, key) == float(DEFAULTS[key])


@_sync
async def test_group_setting_without_default_raises(moddb: str) -> None:
    with pytest.raises(KeyError):
        await database.get_group(-100, "no_such_key")


@_sync
async def test_stat_inc_accumulates_and_defaults_to_zero(moddb: str) -> None:
    assert await database.stat_get("deleted") == 0
    await database.stat_inc("deleted")
    await database.stat_inc("deleted", 4)
    assert await database.stat_get("deleted") == 5


@_sync
async def test_whitelist_is_a_set_and_ignores_duplicates(moddb: str) -> None:
    await database.wl_add(42)
    await database.wl_add(42)
    await database.wl_add(7)
    assert await database.wl_all() == {42, 7}


@_sync
async def test_group_add_replace_list_and_delete(moddb: str) -> None:
    await database.group_add(-1001, "first")
    await database.group_add(-1001, "renamed")
    await database.group_add(-1002, "second")
    assert await database.groups_all() == {-1001, -1002}
    assert sorted(await database.groups_detail()) == [(-1002, "second"), (-1001, "renamed")]
    await database.group_del(-1001)
    assert await database.groups_all() == {-1002}


@_sync
async def test_refresh_enabled_mirrors_registered_groups(moddb: str) -> None:
    await database.group_add(-1001, "a")
    await database.group_add(-1002, "b")
    ENABLED.add(-999)
    await database.refresh_enabled()
    assert set(ENABLED) == {-1001, -1002}


@_sync
async def test_warns_count_up_and_reset(moddb: str) -> None:
    assert await database.warns_inc(-1001, 5) == 1
    assert await database.warns_inc(-1001, 5) == 2
    assert await database.warns_inc(-1001, 6) == 1
    await database.warns_reset(-1001, 5)
    assert await database.warns_inc(-1001, 5) == 1
    assert await database.warns_inc(-1001, 6) == 2


def test_day_of_uses_local_calendar_day() -> None:
    ts = 1_700_000_000
    assert database.day_of(ts) == time.strftime("%Y-%m-%d", time.localtime(ts))


@_sync
async def test_event_log_writes_raw_row_and_daily_counter(moddb: str) -> None:
    from telegram_modbot.infrastructure.database import daily, events

    now = int(time.time())
    await database.ev_log(-1001, 5, now, "text", 12)
    await database.ev_log(-1001, 5, now, "photo", 0)
    await database.ev_log(-1001, 6, now, "text", 3)
    raw = await _rows(select(events.c.ts))
    rows = await _rows(
        select(daily.c.user_id, daily.c.msgs)
        .where(daily.c.chat_id == -1001, daily.c.day == database.day_of(now))
        .order_by(daily.c.user_id)
    )
    assert len(raw) == 3
    assert rows == [(5, 2), (6, 1)]


@_sync
async def test_analytics_prune_drops_old_events_but_keeps_daily(moddb: str) -> None:
    from telegram_modbot.infrastructure.database import daily, events

    old = int(time.time()) - 91 * 86400
    recent = int(time.time())
    await database.ev_log(-1001, 5, old, "text", 1)
    await database.ev_log(-1001, 5, recent, "text", 1)
    await database.analytics_prune(90)
    raw = await _rows(select(events.c.ts))
    daily_total = await _rows(select(daily.c.msgs))
    assert raw == [(recent,)]
    assert sum(r[0] for r in daily_total) == 2


@_sync
async def test_run_select_returns_rows_for_raw_statement(moddb: str) -> None:
    from telegram_modbot.infrastructure.database import whitelist

    await database.wl_add(1)
    await database.wl_add(2)
    rows = await _rows(select(whitelist.c.uid).where(whitelist.c.uid > 1).order_by(whitelist.c.uid))
    assert rows == [(2,)]
