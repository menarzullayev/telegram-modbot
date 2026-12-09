"""The Kurigram log context must survive an error: the framework logs it after the wrapper returned.

Decision 0008.76, the same rule as docs/standards/logging.
"""

import contextlib

import pytest
import structlog

from telegram_modbot.infrastructure.observability.context_kurigram import log_context

pytestmark = pytest.mark.asyncio


async def test_kurigram_error_keeps_the_handler_context() -> None:
    structlog.contextvars.clear_contextvars()

    @log_context
    async def fails(client: object, update: object) -> None:
        raise ValueError("boom")

    with contextlib.suppress(ValueError):
        await fails(None, None)
    assert "fails" in structlog.contextvars.get_contextvars()["handler"]
    structlog.contextvars.clear_contextvars()
