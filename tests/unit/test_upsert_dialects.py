"""Per-dialect upsert statements (0008.45): compiled, not executed, so every dialect is covered on
every leg. Also the failure path of ping() and the log-channel seed of db_init."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import mysql, postgresql, sqlite

from telegram_modbot.infrastructure import database, schema


def _compile(name: str, stmt: Any) -> str:
    dialect = {"mysql": mysql, "postgresql": postgresql, "sqlite": sqlite}[name].dialect()
    return str(stmt.compile(dialect=dialect))


def _conn(name: str) -> Any:
    return SimpleNamespace(dialect=SimpleNamespace(name=name))


@pytest.mark.parametrize(
    ("action", "add", "marker"),
    [
        ("ignore", "", "INSERT IGNORE"),
        ("replace", "", "ON DUPLICATE KEY UPDATE"),
        ("add", "v", "ON DUPLICATE KEY UPDATE"),
    ],
)
def test_mysql_upsert_shapes(action: str, add: str, marker: str) -> None:
    stmt = database._upsert(
        _conn("mysql"), schema.settings, {"k": "a", "v": 1.0}, ("k",), action=action, add=add
    )
    assert marker in _compile("mysql", stmt)


@pytest.mark.parametrize(
    ("action", "add", "marker"),
    [
        ("ignore", "", "ON CONFLICT (k) DO NOTHING"),
        ("replace", "", "ON CONFLICT (k) DO UPDATE SET v = excluded.v"),
        ("add", "v", "ON CONFLICT (k) DO UPDATE SET v = (stats.v + "),
    ],
)
def test_postgresql_upsert_shapes(action: str, add: str, marker: str) -> None:
    table = schema.stats if action == "add" else schema.settings
    stmt = database._upsert(
        _conn("postgresql"), table, {"k": "a", "v": 1}, ("k",), action=action, add=add
    )
    assert marker in _compile("postgresql", stmt)


def test_unknown_dialect_is_refused() -> None:
    with pytest.raises(RuntimeError, match="unsupported database dialect"):
        database._upsert(
            _conn("oracle"), schema.settings, {"k": "a", "v": 1.0}, ("k",), action="ignore"
        )


def test_ping_reports_an_unreachable_database(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'missing' / 'x.db'}")
    database.reset_engines()
    try:
        assert asyncio.run(database.ping()) is False
    finally:
        database.reset_engines()


def test_db_init_seeds_the_log_channel(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'log.db'}")
    monkeypatch.setattr(database, "LOG_CHANNEL_ID", "-100777")
    database.reset_engines()
    try:
        asyncio.run(database.db_init())

        async def read() -> float:
            return await database.get("log_channel_id")

        assert asyncio.run(read()) == -100777.0
    finally:
        database.reset_engines()
