"""Error reporting to Sentry, without tokens, user ids or message text."""

import logging
import re
from typing import Any

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.types import Event, Hint

# Bot tokens appear in Bot API URLs, which network errors quote.
_TOKEN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return _TOKEN.sub("[token]", value)
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def scrub(event: Event, hint: Hint) -> Event:
    """Keep the message template only: log arguments carry user and chat ids."""
    entry = event.get("logentry")
    if entry:
        event["logentry"] = {"message": str(entry.get("message", ""))}
    event.pop("extra", None)
    cleaned: Event = _redact(event)
    return cleaned


def init_error_reporting(dsn: str | None, environment: str) -> None:
    if not dsn:
        return
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        before_send=scrub,
        # Handlers log and swallow errors: only ERROR records become events (no breadcrumbs).
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR)],
        traces_sample_rate=0.0,
        # No local variables, breadcrumbs, request data or automatic HTTP integrations.
        data_collection={
            "user_info": False,
            "stack_frame_variables": False,
            "http_bodies": [],
            "cookies": {"mode": "off"},
            "url_query_params": {"mode": "off"},
            "database_query_data": False,
            "queues": False,
        },
        max_breadcrumbs=0,
        auto_enabling_integrations=False,
    )
