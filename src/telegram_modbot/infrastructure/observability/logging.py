"""Structured logging for every bot and service (decisions 0008.75-0008.79).

Copy this file into the project (for example `src/<pkg>/infrastructure/observability/logging.py`),
call `configure_logging()` once at the entry point, and declare it for the CI smoke check:

    [tool.tg-standard]
    logging = "<pkg>.infrastructure.observability.logging:configure_logging"

What it guarantees:
* one JSON object per line on stdout (`LOG_FORMAT=console` is for local development only; production
  never sets it, 0008.78);
* `structlog.get_logger()` and stdlib `logging.getLogger()` lines leave through the same chain (0008.75);
* context bound with `structlog.contextvars` (update_id, user_id, chat_id, handler, request_id) is on
  every line, structlog and stdlib alike (0008.76);
* secrets are masked on every line: values under secret-looking keys, and Telegram bot-token-shaped
  substrings anywhere (0008.77).
"""

import logging
import os
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any, TextIO

import structlog

MASK = "***"
# A key is secret when its lower-cased name contains one of these parts (0008.77).
SECRET_KEY_PARTS = (
    "token",
    "password",
    "secret",
    "api_key",
    "authorization",
    "cookie",
    "phone",
    "init_data",
    "session_string",
    "dsn",
)
# Telegram bot token: numeric bot id, a colon, then 30+ url-safe characters.
BOT_TOKEN_RE = re.compile(r"(?<!\d)\d{5,16}:[A-Za-z0-9_-]{30,}")
LOG_FORMATS = ("json", "console")


def is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in SECRET_KEY_PARTS)


def mask(value: Any) -> Any:
    """Return `value` with secret keys and bot-token-shaped substrings masked, recursively."""
    if isinstance(value, str):
        return BOT_TOKEN_RE.sub(MASK, value)
    if isinstance(value, Mapping):
        return {k: MASK if is_secret_key(str(k)) else mask(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [mask(item) for item in value]
    return value


def redact_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: mask secrets in every field of the event, the message included."""
    return {k: MASK if is_secret_key(str(k)) else mask(v) for k, v in event_dict.items()}


def _shared_processors() -> list[structlog.typing.Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]


def configure_logging(
    level: str = "INFO", *, log_format: str | None = None, stream: TextIO | None = None
) -> None:
    """Route structlog and stdlib logging through one redacting chain to `stream` (stdout by default)."""
    fmt = (log_format or os.environ.get("LOG_FORMAT") or "json").lower()
    if fmt not in LOG_FORMATS:
        msg = f"LOG_FORMAT must be one of {LOG_FORMATS}, got {fmt!r}"
        raise ValueError(msg)
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if fmt == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            *_shared_processors(),
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        # Lines from stdlib loggers (aiogram, SQLAlchemy, aiohttp, ...) get the same fields, `extra=` included.
        foreign_pre_chain=[*_shared_processors(), structlog.stdlib.ExtraAdder()],
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            redact_processor,
            renderer,
        ],
    )
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
