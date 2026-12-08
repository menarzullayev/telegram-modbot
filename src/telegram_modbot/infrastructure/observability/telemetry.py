"""Telegram recency and metrics for the userbot (0008.22).

The watchdog in the runtime records a successful getMe; /ready only reads the recorded time.
Labels: none on these series; no user or chat ids.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

READY_WINDOW_S = 300.0

TELEGRAM_OK = Gauge(
    "modbot_telegram_ok_timestamp_seconds",
    "Unix time of the last successful Telegram call",
)
TELEGRAM_ERRORS = Counter("modbot_telegram_errors_total", "Failed Telegram watchdog calls")


class LastTelegramOk:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._at: float | None = None

    def mark(self) -> None:
        self._at = self._clock()
        TELEGRAM_OK.set(self._at)

    def age(self) -> float | None:
        return None if self._at is None else self._clock() - self._at

    def recent(self) -> bool:
        age = self.age()
        return age is not None and age < READY_WINDOW_S


def render() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
