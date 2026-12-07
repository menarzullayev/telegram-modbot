"""One set of names for the behaviour tests: the legacy main.py or the L3 package.

MODBOT_TARGET=legacy runs the same tests against the single-file main.py of origin/master.
"""

import importlib
import os
from types import ModuleType
from typing import Any


def load() -> dict[str, Any]:
    if os.environ.get("MODBOT_TARGET") == "legacy":
        legacy = importlib.import_module("main")  # the pre-L3 file, on PYTHONPATH

        return {
            "app_modules": [legacy],
            "on_message": legacy.on_message,
            "is_admin": legacy.is_admin,
            "enabled_f": legacy.enabled_f,
            "db_init": legacy.db_init,
            "db": legacy.db,
            "ADMINS": legacy.ADMINS,
            "ENABLED": legacy.ENABLED,
            "scam_score_and_hits": legacy.scam_score_and_hits,
            "_fingerprint": legacy._fingerprint,
            "parse_duration": legacy.parse_duration,
        }

    from telegram_modbot.infrastructure import database, state
    from telegram_modbot.modules.analytics import application as analytics
    from telegram_modbot.modules.moderation import application as moderation
    from telegram_modbot.modules.moderation import domain as moderation_domain
    from telegram_modbot.modules.scam import domain as scam_domain
    from telegram_modbot.presentation.bot import filters, handlers

    modules: list[ModuleType] = [handlers, moderation, analytics]
    return {
        "app_modules": modules,
        "on_message": handlers.on_message,
        "is_admin": filters.is_admin,
        "enabled_f": filters.enabled_f,
        "db_init": database.db_init,
        "db": database.db,
        "ADMINS": state.ADMINS,
        "ENABLED": state.ENABLED,
        "scam_score_and_hits": scam_domain.scam_score_and_hits,
        "_fingerprint": scam_domain._fingerprint,
        "parse_duration": moderation_domain.parse_duration,
    }
