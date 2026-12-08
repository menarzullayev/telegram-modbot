"""Characterization of the moderation flow with a fake Telegram client.

The same assertions held for the legacy single-file main.py before the L3 move (0008.17).
"""

import asyncio
from collections.abc import Coroutine
from types import SimpleNamespace
from typing import Any

import pytest

from telegram_modbot.infrastructure import database
from tests.characterization.adapter import load


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    """asyncio.run, then drop the engines: their pooled connections belong to this loop only."""
    try:
        return asyncio.run(coro)
    finally:
        database.reset_engines()


T = load()
CHAT = -1001
ADMIN = 1
USER = 42
WHITELISTED = 43


class FakeApp:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    async def ban_chat_member(self, chat_id: int, user_id: int) -> None:
        self.calls.append(("ban", chat_id, user_id))

    async def send_message(self, chat_id: int, text: str, **_: object) -> None:
        self.calls.append(("send", chat_id, text))

    async def get_me(self) -> SimpleNamespace:
        return SimpleNamespace(id=999, username="modbot")

    async def get_users(self, ids: object) -> list[SimpleNamespace]:
        return []


class FakeMessage:
    def __init__(self, text: str, user_id: int = USER, chat_id: int = CHAT) -> None:
        self.text = text
        self.caption = None
        self.chat = SimpleNamespace(id=chat_id, title="group", type="supergroup")
        self.from_user = SimpleNamespace(
            id=user_id, is_bot=False, first_name="x", last_name=None, username="x"
        )
        for attr in ("sticker", "photo", "video", "animation", "video_note", "document", "voice"):
            setattr(self, attr, None)
        self.reply_to_message = None
        self.deleted = False
        self.replies: list[str] = []

    async def delete(self) -> None:
        self.deleted = True

    async def reply(self, text: str, **_: object) -> None:
        self.replies.append(text)


@pytest.fixture
def fake_app(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    for module in T["app_modules"]:
        monkeypatch.setattr(module, "app", app)
    _run(T["db_init"]())
    T["ADMINS"].clear()
    T["ADMINS"].add(ADMIN)
    T["ENABLED"].clear()
    T["ENABLED"].add(CHAT)
    return app


def run(message: FakeMessage) -> None:
    _run(T["on_message"](None, message))


def test_is_admin_checks_the_sender(fake_app: FakeApp) -> None:
    assert T["is_admin"](None, None, FakeMessage("hi", user_id=ADMIN)) is True
    assert T["is_admin"](None, None, FakeMessage("hi", user_id=USER)) is False


def test_enabled_filter_matches_only_moderated_groups(fake_app: FakeApp) -> None:
    assert T["enabled_f"](None, FakeMessage("hi")) is True
    assert T["enabled_f"](None, FakeMessage("hi", chat_id=-5)) is False


def test_plain_message_takes_no_action(fake_app: FakeApp) -> None:
    message = FakeMessage("salom, qalaysiz?")
    run(message)
    assert fake_app.calls == []
    assert message.deleted is False


def test_two_scam_indicators_delete_and_ban(fake_app: FakeApp) -> None:
    message = FakeMessage("t.me/tonplay baccarat 250k")
    run(message)
    assert message.deleted is True
    assert ("ban", CHAT, USER) in fake_app.calls


def test_one_scam_indicator_deletes_without_ban(fake_app: FakeApp) -> None:
    message = FakeMessage("18+ porn NSFW")
    run(message)
    assert message.deleted is True
    assert not [c for c in fake_app.calls if c[0] == "ban"]


def test_admin_message_is_never_moderated(fake_app: FakeApp) -> None:
    message = FakeMessage("t.me/tonplay baccarat 250k", user_id=ADMIN)
    run(message)
    assert message.deleted is False
    assert fake_app.calls == []


def test_whitelisted_user_is_never_moderated(fake_app: FakeApp) -> None:
    _run(T["wl_add"](WHITELISTED))
    message = FakeMessage("t.me/tonplay baccarat 250k", user_id=WHITELISTED)
    run(message)
    assert message.deleted is False
    assert fake_app.calls == []
