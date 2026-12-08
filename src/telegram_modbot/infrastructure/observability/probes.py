"""Probes on 127.0.0.1 (0008.22): /health (liveness), /ready (the database answers and the last
successful Telegram call is under 5 minutes old), /metrics. Port: MODBOT_HEALTH_PORT, default 8086.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable

from aiohttp import web

from telegram_modbot.infrastructure.observability import telemetry

DEFAULT_PORT = 8086
HOST = "127.0.0.1"


def port_from_env(raw: str | None) -> int:
    value = (raw or "").strip()
    return int(value) if value else DEFAULT_PORT


def build_app(
    last: telemetry.LastTelegramOk, db_ok: Callable[[], Awaitable[bool]]
) -> web.Application:
    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def ready(_: web.Request) -> web.Response:
        database = bool(await db_ok())
        telegram = last.recent()
        ok = database and telegram
        body = {
            "status": "ready" if ok else "not_ready",
            "db": database,
            "telegram_recent": telegram,
        }
        return web.json_response(body, status=200 if ok else 503)

    async def prom(_: web.Request) -> web.Response:
        payload, content_type = telemetry.render()
        return web.Response(body=payload, content_type=content_type.split(";")[0])

    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_get("/ready", ready)
    app.router.add_get("/metrics", prom)
    return app


async def start(
    last: telemetry.LastTelegramOk,
    db_ok: Callable[[], Awaitable[bool]],
    port: int | None = None,
) -> web.AppRunner:
    runner = web.AppRunner(build_app(last, db_ok))
    await runner.setup()
    env_port = port_from_env(os.environ.get("MODBOT_HEALTH_PORT"))
    site = web.TCPSite(runner, HOST, port if port is not None else env_port)
    await site.start()
    return runner
