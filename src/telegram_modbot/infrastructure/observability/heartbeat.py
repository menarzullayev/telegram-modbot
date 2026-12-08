"""Healthchecks.io heartbeat: `/start` at startup, a ping while healthy, `/fail` when not.

Every URL carries `?create=1`, so the check appears on its first ping. The schedule (period 2
minutes, grace 3 minutes) is set in the Healthchecks.io UI: a ping key cannot set it.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable

import aiohttp
import structlog

log = structlog.get_logger(__name__)

INTERVAL = 60.0


async def ping(session: aiohttp.ClientSession, key: str, slug: str, signal: str = "") -> None:
    url = f"https://hc-ping.com/{key}/{slug}{signal}?create=1"
    try:
        async with session.get(url) as response:
            response.raise_for_status()
    except (aiohttp.ClientError, TimeoutError) as error:
        # The URL holds the ping key: log the error type only.
        log.warning("heartbeat_failed", error=type(error).__name__)


async def beat_forever(
    session: aiohttp.ClientSession,
    key: str,
    slug: str,
    healthy: Callable[[], Awaitable[bool]],
) -> None:
    while True:
        await asyncio.sleep(INTERVAL)
        await ping(session, key, slug, "" if await healthy() else "/fail")


@contextlib.asynccontextmanager
async def heartbeat(
    key: str | None, slug: str, healthy: Callable[[], Awaitable[bool]]
) -> AsyncIterator[None]:
    """Run the heartbeat for as long as the block runs. No key: monitoring off."""
    if not key:
        yield
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        await ping(session, key, slug, "/start")
        task = asyncio.create_task(beat_forever(session, key, slug, healthy))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
