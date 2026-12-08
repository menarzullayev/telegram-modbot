"""Characterization of infrastructure/database.py (sqlite3) before the SQLAlchemy move (0008.45).

Each test pins observable behaviour the moderation flow relies on. They run against a throwaway
SQLite file; the live moderation.db is never opened.
"""

import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from telegram_modbot.config import DEFAULTS
from telegram_modbot.infrastructure import database
from telegram_modbot.infrastructure.state import ENABLED


@pytest.fixture
def moddb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "throwaway.db"
    monkeypatch.setattr(database, "DB_PATH", str(path))
    ENABLED.clear()
    database.db_init()
    yield path
    ENABLED.clear()


def test_init_creates_every_table_and_seeds_defaults(moddb: Path) -> None:
    con = sqlite3.connect(moddb)
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    expected = {
        "settings", "whitelist", "bans", "stats", "groups", "warns",
        "events", "daily", "membership", "group_settings", "scam_messages",
    }  # fmt: skip
    assert expected <= names
    for key, value in DEFAULTS.items():
        assert database.get(key) == pytest.approx(float(value))


def test_init_is_idempotent_and_keeps_changed_values(moddb: Path) -> None:
    database.setv("threshold", 0.9)
    database.db_init()
    assert database.get("threshold") == pytest.approx(0.9)


def test_get_unknown_key_falls_back_to_defaults(moddb: Path) -> None:
    assert database.get("video_frames") == float(DEFAULTS["video_frames"])


def test_setv_replaces_and_get_int_rounds(moddb: Path) -> None:
    database.setv("video_frames", "7.6")
    assert database.get("video_frames") == 7.6
    assert database.get_int("video_frames") == 8
    database.setv("video_frames", 3)
    assert database.get_int("video_frames") == 3


def test_group_setting_falls_back_then_stores_per_chat(moddb: Path) -> None:
    key = "threshold"
    assert database.get_group(-100, key) == float(DEFAULTS[key])
    database.set_group(-100, key, 0.6)
    database.set_group(-200, key, 0.7)
    assert database.get_group(-100, key) == pytest.approx(0.6)
    assert database.get_group(-200, key) == pytest.approx(0.7)
    assert database.get_group(-300, key) == float(DEFAULTS[key])


def test_group_setting_without_default_raises(moddb: Path) -> None:
    with pytest.raises(KeyError):
        database.get_group(-100, "no_such_key")


def test_stat_inc_accumulates_and_defaults_to_zero(moddb: Path) -> None:
    assert database.stat_get("deleted") == 0
    database.stat_inc("deleted")
    database.stat_inc("deleted", 4)
    assert database.stat_get("deleted") == 5


def test_whitelist_is_a_set_and_ignores_duplicates(moddb: Path) -> None:
    database.wl_add(42)
    database.wl_add(42)
    database.wl_add(7)
    assert database.wl_all() == {42, 7}


def test_group_add_replace_list_and_delete(moddb: Path) -> None:
    database.group_add(-1001, "first")
    database.group_add(-1001, "renamed")
    database.group_add(-1002, "second")
    assert database.groups_all() == {-1001, -1002}
    assert sorted(database.groups_detail()) == [(-1002, "second"), (-1001, "renamed")]
    database.group_del(-1001)
    assert database.groups_all() == {-1002}


def test_refresh_enabled_mirrors_registered_groups(moddb: Path) -> None:
    database.group_add(-1001, "a")
    database.group_add(-1002, "b")
    ENABLED.add(-999)
    database.refresh_enabled()
    assert set(ENABLED) == {-1001, -1002}


def test_warns_count_up_and_reset(moddb: Path) -> None:
    assert database.warns_inc(-1001, 5) == 1
    assert database.warns_inc(-1001, 5) == 2
    assert database.warns_inc(-1001, 6) == 1
    database.warns_reset(-1001, 5)
    assert database.warns_inc(-1001, 5) == 1
    assert database.warns_inc(-1001, 6) == 2


def test_day_of_uses_local_calendar_day() -> None:
    ts = 1_700_000_000
    assert database.day_of(ts) == time.strftime("%Y-%m-%d", time.localtime(ts))


def test_event_log_writes_raw_row_and_daily_counter(moddb: Path) -> None:
    now = int(time.time())
    database.ev_log(-1001, 5, now, "text", 12)
    database.ev_log(-1001, 5, now, "photo", 0)
    database.ev_log(-1001, 6, now, "text", 3)
    con = sqlite3.connect(moddb)
    raw = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    daily = con.execute(
        "SELECT user_id, msgs FROM daily WHERE chat_id=? AND day=? ORDER BY user_id",
        (-1001, database.day_of(now)),
    ).fetchall()
    con.close()
    assert raw == 3
    assert daily == [(5, 2), (6, 1)]


def test_analytics_prune_drops_old_events_but_keeps_daily(moddb: Path) -> None:
    old = int(time.time()) - 91 * 86400
    recent = int(time.time())
    database.ev_log(-1001, 5, old, "text", 1)
    database.ev_log(-1001, 5, recent, "text", 1)
    database.analytics_prune(90)
    con = sqlite3.connect(moddb)
    raw = con.execute("SELECT ts FROM events").fetchall()
    daily_total = con.execute("SELECT SUM(msgs) FROM daily").fetchone()[0]
    con.close()
    assert raw == [(recent,)]
    assert daily_total == 2


def test_q_returns_rows_for_raw_sql(moddb: Path) -> None:
    database.wl_add(1)
    database.wl_add(2)
    rows = database._q("SELECT uid FROM whitelist WHERE uid > ? ORDER BY uid", (1,))
    assert rows == [(2,)]
