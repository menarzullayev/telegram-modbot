"""Bind the update context to every log line of a Kurigram/Pyrogram userbot (decision 0008.76).

    @app.on_message(filters.private)
    @log_context
    async def on_private(client: Client, message: Message) -> None: ...

No Kurigram import is needed: the wrapper reads `id`, `from_user.id` and `chat.id` when present.
Only numeric ids are bound: never username, phone or message text.
"""

import functools
from collections.abc import Awaitable, Callable
from typing import Any

import structlog


def _update_ids(update: Any) -> dict[str, Any]:
    user = getattr(update, "from_user", None)
    chat = getattr(update, "chat", None)
    if chat is None:  # callback queries carry the chat on their message
        chat = getattr(getattr(update, "message", None), "chat", None)
    return {
        "update_id": getattr(update, "id", None),
        "user_id": getattr(user, "id", None),
        "chat_id": getattr(chat, "id", None),
    }


def log_context[**P, R](func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Wrap a handler `(client, update, ...)`: clean context, ids and handler name while it runs."""

    @functools.wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        update = args[1] if len(args) > 1 else None
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            handler=f"{func.__module__}.{func.__qualname__}", **_update_ids(update)
        )
        result = await func(*args, **kwargs)
        # On an error the context stays: the framework logs the exception after this frame, and the
        # next update or request starts clean.
        structlog.contextvars.clear_contextvars()
        return result

    return wrapper
