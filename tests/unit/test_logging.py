"""Logging setup and Kurigram context (decisions 0008.75-0008.79), without network access."""

import asyncio
import io
import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest
import structlog

from telegram_modbot.infrastructure.observability.context_kurigram import log_context
from telegram_modbot.infrastructure.observability.logging import MASK, configure_logging

# Built at run time so no token-shaped literal sits in the source (secret scanners).
FAKE_BOT_TOKEN = "12345678" + ":" + "fake" * 9
FAKE_SECRET = "not-a-real-secret-" + "value"


@pytest.fixture
def buf(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    structlog.contextvars.clear_contextvars()
    out = io.StringIO()
    configure_logging(stream=out)
    return out


def lines(out: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


def test_structlog_line_is_json_with_required_keys(buf: io.StringIO) -> None:
    structlog.get_logger("app").info("started", workers=2)
    (line,) = lines(buf)
    assert line["event"] == "started"
    assert line["level"] == "info"
    assert line["logger"] == "app"
    assert line["workers"] == 2
    assert line["timestamp"].endswith("Z")


def test_stdlib_line_goes_through_the_same_chain(buf: io.StringIO) -> None:
    logging.getLogger("aiogram.dispatcher").warning(
        "polling %s", "stopped", extra={"api_key": FAKE_SECRET}
    )
    (line,) = lines(buf)
    assert line["event"] == "polling stopped"
    assert line["level"] == "warning"
    assert line["api_key"] == MASK


def test_secret_keys_and_bot_tokens_are_masked(buf: io.StringIO) -> None:
    log = structlog.get_logger("app")
    log.info(
        f"connecting with {FAKE_BOT_TOKEN}",
        token=FAKE_SECRET,
        db={"dsn": FAKE_SECRET, "host": "db"},
        headers=[{"Authorization": FAKE_SECRET}],
        init_data=FAKE_SECRET,
        phone_number=FAKE_SECRET,
        url=f"https://api.telegram.org/bot{FAKE_BOT_TOKEN}/getMe",
        user_id=42,
    )
    raw = buf.getvalue()
    assert FAKE_SECRET not in raw
    assert FAKE_BOT_TOKEN not in raw
    (line,) = lines(buf)
    assert line["token"] == MASK
    assert line["db"] == {"dsn": MASK, "host": "db"}
    assert line["user_id"] == 42  # numeric ids are not secrets (0008.76)


def test_exception_text_is_masked(buf: io.StringIO) -> None:
    try:
        raise RuntimeError(f"bad token {FAKE_BOT_TOKEN}")
    except RuntimeError:
        logging.getLogger("app").exception("send failed")
    assert FAKE_BOT_TOKEN not in buf.getvalue()
    assert "RuntimeError" in lines(buf)[0]["exception"]


def test_bound_context_is_on_structlog_and_stdlib_lines(buf: io.StringIO) -> None:
    structlog.contextvars.bind_contextvars(update_id=7, user_id=8, chat_id=9)
    structlog.get_logger("app").info("a")
    logging.getLogger("lib").info("b")
    for line in lines(buf):
        assert (line["update_id"], line["user_id"], line["chat_id"]) == (7, 8, 9)
    structlog.contextvars.clear_contextvars()


def test_console_format_only_on_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_FORMAT", "console")
    out = io.StringIO()
    configure_logging(stream=out)
    structlog.get_logger("app").info("hello", token=FAKE_SECRET)
    text = out.getvalue()
    assert "hello" in text
    assert FAKE_SECRET not in text
    with pytest.raises(json.JSONDecodeError):
        json.loads(text.splitlines()[0])


def test_unknown_log_format_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_FORMAT", "xml")
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        configure_logging(stream=io.StringIO())


def test_kurigram_wrapper_binds_ids_and_handler() -> None:
    seen: dict[str, Any] = {}

    @log_context
    async def on_callback(_client: Any, _update: Any) -> str:
        seen.update(structlog.contextvars.get_contextvars())
        return "ok"

    query = SimpleNamespace(
        id=3, from_user=SimpleNamespace(id=7), message=SimpleNamespace(chat=SimpleNamespace(id=9))
    )
    assert asyncio.run(on_callback(object(), query)) == "ok"
    assert (seen["update_id"], seen["user_id"], seen["chat_id"]) == (3, 7, 9)
    assert seen["handler"].endswith("on_callback")
    assert structlog.contextvars.get_contextvars() == {}
