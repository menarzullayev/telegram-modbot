"""Coverage of the awaited database paths in handlers, moderation, analytics, nudenet and main.

Telegram is replaced by a small fake client and fake messages; the database is the real layer on a
throwaway SQLite file (or DATABASE_URL when the db-matrix sets it). No test talks to Telegram.
"""

import asyncio
import os
import tempfile
from collections.abc import AsyncIterator, Coroutine, Iterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pyrogram.enums import ChatMemberStatus

from telegram_modbot.config import DEFAULTS
from telegram_modbot.infrastructure import database, schema
from telegram_modbot.infrastructure.state import ADMINS, ENABLED
from telegram_modbot.modules.analytics import application as analytics
from telegram_modbot.modules.moderation import application as moderation
from telegram_modbot.presentation.bot import handlers
from telegram_modbot.runtime import main as main_mod

# Typed as Any: the fakes stand in for pyrogram objects, which the handlers annotate.
H: Any = handlers
M: Any = moderation
A: Any = analytics

CHAT = -1001
ADMIN = 1
USER = 42
BOT = 999


class FakeApp:
    """Records Telegram side effects. Admin status is configurable per test."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.bot_status = ChatMemberStatus.ADMINISTRATOR
        self.history: list[SimpleNamespace] = []

    async def get_chat_member(self, chat_id: int, user_id: int) -> SimpleNamespace:
        status = self.bot_status if user_id == BOT else ChatMemberStatus.ADMINISTRATOR
        return SimpleNamespace(status=status)

    async def get_me(self) -> SimpleNamespace:
        return SimpleNamespace(id=BOT, username="modbot")

    async def ban_chat_member(self, chat_id: int, user_id: int) -> None:
        self.calls.append(("ban", chat_id, user_id))

    async def unban_chat_member(self, chat_id: int, user_id: int) -> None:
        self.calls.append(("unban", chat_id, user_id))

    async def restrict_chat_member(self, chat_id: int, user_id: int, perms: object) -> None:
        self.calls.append(("restrict", chat_id, user_id))

    async def send_message(self, chat_id: int, text: str, **_: object) -> None:
        self.calls.append(("send", chat_id, text))

    async def send_photo(self, chat_id: int, path: str, **_: object) -> None:
        self.calls.append(("photo", chat_id, path))

    async def get_users(self, ids: object) -> SimpleNamespace:
        return SimpleNamespace(id=77, username="found", first_name="Found")

    async def search_messages(
        self, chat_id: int, from_user: int, limit: int
    ) -> AsyncIterator[SimpleNamespace]:
        for m in self.history[:limit]:
            yield m

    async def delete_messages(self, chat_id: int, ids: list[int]) -> None:
        self.calls.append(("delete", chat_id, tuple(ids)))

    async def get_chat_members(self, chat_id: int, **_: object) -> AsyncIterator[Any]:
        no_admins: list[Any] = []  # empty: no admins to load
        for member in no_admins:
            yield member


class FakeMessage:
    """Minimal pyrogram.Message stand-in: unknown media attributes read as None."""

    def __init__(
        self,
        text: str = "",
        user_id: int = USER,
        chat_id: int = CHAT,
        *,
        reply_to: FakeMessage | None = None,
        download_path: str | None = None,
        **media: Any,
    ) -> None:
        self.text = text
        self.caption = None
        self.chat = SimpleNamespace(id=chat_id, title="grp")
        self.from_user = SimpleNamespace(id=user_id, username=f"u{user_id}", first_name="U")
        self.date = datetime.now()  # noqa: DTZ005  # test clock, local time like the bot
        self.reply_to_message = reply_to
        self.id = 1
        self.deleted = False
        self.replies: list[str] = []
        self._download = download_path
        self._media = media

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return self._media.get(name)

    async def reply(self, text: str, **_: object) -> None:
        self.replies.append(text)

    async def delete(self) -> None:
        self.deleted = True

    async def download(self, file_name: str | None = None) -> str | None:
        return self._download


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    try:
        return asyncio.run(coro)
    finally:
        database.reset_engines()


async def _reset_schema() -> None:
    async with database._engine().begin() as conn:
        await conn.run_sync(schema.metadata.drop_all)
    await database.db_init()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeApp]:
    url = os.environ.get("DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path / 'h.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))  # paths.py pins /tmp, absent on Windows
    database.reset_engines()
    ENABLED.clear()
    ADMINS.clear()
    _run(_reset_schema())
    ENABLED.add(CHAT)
    ADMINS.add(ADMIN)
    fake = FakeApp()
    for module in (handlers, moderation, analytics):
        monkeypatch.setattr(module, "app", fake)
    yield fake
    ENABLED.clear()
    ADMINS.clear()
    database.reset_engines()


def _sent(app: FakeApp) -> list[tuple[Any, ...]]:
    return [c for c in app.calls if c[0] == "send"]


# ---------------- addhere / settings / admin commands ----------------
def test_addhere_registers_the_group_and_reports(world: FakeApp) -> None:
    async def scenario() -> None:
        ENABLED.clear()
        await database.refresh_enabled()
        msg = FakeMessage("/addhere", user_id=ADMIN)
        await H.addhere_cmd(None, msg)
        assert msg.replies == ["✅ Bu guruh moderatsiyaga qo'shildi."]
        assert CHAT in await database.groups_all()
        assert CHAT in ENABLED

    _run(scenario())


def test_addhere_refuses_without_bot_admin_and_when_already_added(world: FakeApp) -> None:
    async def scenario() -> None:
        world.bot_status = ChatMemberStatus.MEMBER
        msg = FakeMessage("/addhere", user_id=ADMIN)
        await H.addhere_cmd(None, msg)
        assert "ADMIN qiling" in msg.replies[0]
        assert CHAT not in await database.groups_all()

        world.bot_status = ChatMemberStatus.ADMINISTRATOR
        again = FakeMessage("/addhere", user_id=ADMIN)
        await H.addhere_cmd(None, again)
        assert again.replies == ["ℹ️ Bu guruh allaqachon qo'shilgan."]

    _run(scenario())


def test_settings_commands_store_per_group_values(world: FakeApp) -> None:
    async def scenario() -> None:
        await H.cmd(None, FakeMessage("/threshold 0.7"))
        assert await database.get_group(CHAT, "threshold") == pytest.approx(0.7)
        await H.cmd(None, FakeMessage("/threshold 9"))
        assert await database.get_group(CHAT, "threshold") == 1.0  # clamped

        await H.cmd(None, FakeMessage("/suspicious_low 0.3"))
        assert await database.get_group(CHAT, "suspicious_low") == pytest.approx(0.3)
        await H.cmd(None, FakeMessage("/frames 4"))
        assert await database.get_group(CHAT, "video_frames") == 4
        await H.cmd(None, FakeMessage("/video off"))
        assert await database.get_group(CHAT, "check_video") == 0
        await H.cmd(None, FakeMessage("/warn_limit 2"))
        assert await database.get_group(CHAT, "warn_limit") == 2

        await H.cmd(None, FakeMessage("/whitelist 555"))
        assert 555 in await database.wl_all()

    _run(scenario())


def test_modstats_groups_and_delhere(world: FakeApp) -> None:
    async def scenario() -> None:
        await database.stat_inc("scanned", 3)
        msg = FakeMessage("/modstats")
        await H.cmd(None, msg)
        assert "scanned: 3" in msg.replies[0]
        assert "threshold=" in msg.replies[0]

        groups = FakeMessage("/groups")
        await H.cmd(None, groups)
        assert "grp" in groups.replies[0] or "Guruh" in groups.replies[0]

        await H.cmd(None, FakeMessage("/delhere"))
        assert CHAT not in await database.groups_all()
        assert CHAT not in ENABLED

    _run(scenario())


def test_modcmd_ban_unban_and_warn_until_the_limit(world: FakeApp) -> None:
    async def scenario() -> None:
        target = FakeMessage("", user_id=USER)
        world.history = [SimpleNamespace(id=5), SimpleNamespace(id=6)]

        ban = FakeMessage("/ban spam", user_id=ADMIN, reply_to=target)
        await H.modcmd(None, ban)
        assert ("ban", CHAT, USER) in world.calls
        assert ("delete", CHAT, (5, 6)) in world.calls
        assert await database.stat_get("manual_ban") == 1

        unban = FakeMessage("/unban", user_id=ADMIN, reply_to=target)
        await H.modcmd(None, unban)
        assert ("unban", CHAT, USER) in world.calls

        await database.setv("warn_limit", 2)
        first = FakeMessage("/warn", user_id=ADMIN, reply_to=target)
        await H.modcmd(None, first)
        assert await database.warns_inc(CHAT, USER) == 2  # one stored by /warn, this is the second
        second = FakeMessage("/warn bad", user_id=ADMIN, reply_to=target)
        await H.modcmd(None, second)
        assert any("ogohlantirildi" in t for t in [c[2] for c in _sent(world)])
        assert ("ban", CHAT, USER) in world.calls

    _run(scenario())


def test_modcmd_refuses_an_admin_target(world: FakeApp) -> None:
    async def scenario() -> None:
        target = FakeMessage("", user_id=ADMIN)
        msg = FakeMessage("/ban", user_id=ADMIN, reply_to=target)
        await H.modcmd(None, msg)
        assert msg.replies == ["⚠️ Himoyalangan (admin) foydalanuvchiga nisbatan bo'lmaydi."]
        assert not [c for c in world.calls if c[0] == "ban"]

    _run(scenario())


def test_modcmd_without_target_asks_for_one(world: FakeApp) -> None:
    async def scenario() -> None:
        msg = FakeMessage("/kick", user_id=ADMIN)
        await H.modcmd(None, msg)
        assert msg.replies == ["⚠️ Reply qiling yoki /kick @user|id ko'rsating."]

    _run(scenario())


# ---------------- activity, membership, statistics ----------------
def test_activity_and_membership_are_recorded(world: FakeApp) -> None:
    async def scenario() -> None:
        await H.on_activity(None, FakeMessage("salom"))
        assert await database.groups_all() == set()  # activity alone does not register a group
        rows = await database.run_select(
            schema.events.select().with_only_columns(schema.events.c.mtype)
        )
        assert rows == [("text",)]

        joined = SimpleNamespace(
            chat=SimpleNamespace(id=CHAT),
            old_chat_member=SimpleNamespace(status=ChatMemberStatus.LEFT, user=None),
            new_chat_member=SimpleNamespace(
                status=ChatMemberStatus.MEMBER, user=SimpleNamespace(id=USER)
            ),
        )
        await H.on_member(None, joined)
        actions = await database.run_select(schema.membership.select())
        assert [(r[0], r[1], r[3]) for r in actions] == [(CHAT, USER, "join")]

    _run(scenario())


def test_stats_command_sends_the_report_and_the_chart(world: FakeApp) -> None:
    async def scenario() -> None:
        await database.ev_log(CHAT, USER, int(datetime.now().timestamp()), "text", 4)  # noqa: DTZ005
        msg = FakeMessage("/stats")
        await H.stats_cmd(None, msg)
        assert "Guruh statistikasi" in msg.replies[0]
        assert [c[:2] for c in world.calls if c[0] == "photo"] == [("photo", CHAT)]

    _run(scenario())


def test_stats_report_counts_members_and_media(world: FakeApp) -> None:
    async def scenario() -> None:
        now = int(datetime.now().timestamp())  # noqa: DTZ005
        await database.ev_log(CHAT, USER, now, "photo", 0)
        await database.ev_log(CHAT, USER, now, "text", 3)
        await database.ev_log(CHAT, 7, now, "text", 3)
        await database.membership_add(CHAT, USER, now, "join")
        await database.membership_add(CHAT, USER, now, "leave")
        text = await A.stats_report(CHAT)
        assert "Bugun: <b>3</b>" in text
        assert "DAU (bugun): <b>2</b>" in text
        assert "+1 / −1" in text
        assert "photo:1" in text

    _run(scenario())


def test_make_chart_writes_a_png(world: FakeApp, tmp_path: Path) -> None:
    async def scenario() -> None:
        now = int(datetime.now().timestamp())  # noqa: DTZ005
        await database.ev_log(CHAT, USER, now, "text", 1)
        out = tmp_path / "chart.png"
        await A.make_chart(CHAT, str(out))
        assert out.exists()
        assert out.stat().st_size > 0

    _run(scenario())


# ---------------- media moderation path ----------------
def test_media_message_is_scored_and_removed(
    world: FakeApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = tmp_path / "m.jpg"
    image.write_bytes(b"x")

    def fake_score(path: str, thr: float) -> tuple[float, list[str]]:
        assert thr == pytest.approx(float(DEFAULTS["threshold"]))
        return 0.99, ["FEMALE_BREAST_EXPOSED"]

    monkeypatch.setattr(handlers, "score_image", fake_score)

    async def scenario() -> None:
        msg = FakeMessage("", photo=SimpleNamespace(file_id="p"), download_path=str(image))
        await H.on_message(None, msg)
        assert await database.stat_get("scanned") == 1
        assert msg.deleted or any(c[0] == "ban" for c in world.calls)

    _run(scenario())


def test_video_message_uses_the_frame_scorer(
    world: FakeApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "v.mp4"
    clip.write_bytes(b"x")
    seen: dict[str, object] = {}

    def fake_video(path: str, frames: int, thr: float) -> tuple[float, list[str]]:
        seen.update(frames=frames, thr=thr)
        return 0.0, []

    monkeypatch.setattr(handlers, "score_video", fake_video)

    async def scenario() -> None:
        msg = FakeMessage("", video=SimpleNamespace(file_id="v"), download_path=str(clip))
        await H.on_message(None, msg)
        assert seen["frames"] == int(DEFAULTS["video_frames"])
        assert await database.stat_get("scanned") == 1

    _run(scenario())


# ---------------- moderation application ----------------
def test_moderation_ban_and_suspicious_paths_are_logged(world: FakeApp) -> None:
    async def scenario() -> None:
        target = SimpleNamespace(id=USER, username="bad", first_name="Bad")
        msg = FakeMessage("spam")
        await M.act_ban_custom(msg, target, detail="d", chat_text="gone")
        assert ("ban", CHAT, USER) in world.calls
        assert await database.stat_get("banned") == 1
        bans = await database.run_select(schema.bans.select())
        assert bans
        assert bans[0][0] == USER

        await M.act_suspicious(msg, target, 0.5, is_video=False)
        assert await database.stat_get("suspicious") == 1
        await M.act_scam_suspicious(msg, target, 0.9, ["x"])
        assert await database.stat_get("suspicious") == 2
        await M.act_scam_repeat_warn(msg, target, 0.9, ["x"], "repeat")
        assert await database.stat_get("suspicious") == 3

    _run(scenario())


def test_moderation_resolves_users_by_argument_and_reply(world: FakeApp) -> None:
    async def scenario() -> None:
        found = await M.resolve_arg_user("@found")
        assert found is not None
        assert found.id == 77
        assert await M.resolve_arg_user("") is None

        reply = FakeMessage("", user_id=USER)
        by_reply = FakeMessage("/ban", reply_to=reply)
        user, extra = await M.cmd_target(by_reply)
        assert user is reply.from_user
        assert extra == []

        by_arg = FakeMessage("/ban @found because")
        user, extra = await M.cmd_target(by_arg)
        assert user is not None
        assert user.id == 77
        assert extra == ["because"]

    _run(scenario())


def test_periodic_refresh_runs_one_pass_then_stops(
    world: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Stop(BaseException):
        pass

    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) > 1:
            raise Stop

    monkeypatch.setattr("telegram_modbot.modules.moderation.application.asyncio.sleep", fake_sleep)

    async def scenario() -> None:
        await database.group_add(CHAT, "kept")
        with pytest.raises(Stop):
            await M.periodic_refresh()
        assert sleeps[0] == 1800

    _run(scenario())


# ---------------- nudenet video scoring ----------------
def test_score_video_scores_every_extracted_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telegram_modbot.infrastructure import nudenet

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))  # paths.py pins /tmp, absent on Windows

    def fake_ffmpeg(argv: list[str], **_: object) -> None:
        pattern = argv[-1]
        for i in range(2):
            Path(pattern % (i + 1)).write_bytes(b"jpg")

    scores = iter([(0.2, ["a"]), (0.8, ["b"])])
    monkeypatch.setattr("telegram_modbot.infrastructure.nudenet.subprocess.run", fake_ffmpeg)
    monkeypatch.setattr(nudenet, "score_image", lambda path, thr: next(scores))
    best, labels = nudenet.score_video(str(tmp_path / "clip.mp4"), 2, 0.5)
    assert best == pytest.approx(0.8)
    assert labels == ["b"]


# ---------------- runtime bootstrap ----------------
def test_main_adds_the_target_group_when_none_is_registered(
    world: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeStart:
        def __init__(self) -> None:
            self.handlers: list[object] = []

        def add_handler(self, handler: object, group: int = 0) -> None:
            self.handlers.append(handler)

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

        async def get_me(self) -> SimpleNamespace:
            return SimpleNamespace(id=BOT, username="modbot")

    async def no_admins() -> None:
        return None

    async def no_log(_: str) -> None:
        return None

    monkeypatch.setattr(main_mod, "app", FakeStart())
    monkeypatch.setattr(main_mod, "load_all_admins", no_admins)
    monkeypatch.setattr(main_mod, "logmsg", no_log)
    monkeypatch.setattr(main_mod, "run_until_stopped", no_admins)
    monkeypatch.setattr(main_mod, "start_error_reporting", lambda: None)

    async def scenario() -> None:
        # db_init seeds target_chat_id from TARGET_CHAT_ID
        monkeypatch.setattr(database, "TARGET_CHAT_ID", "-100500")
        await _reset_schema()
        await main_mod.main(check=True)
        assert len(await database.groups_all()) == 1

    _run(scenario())
