"""One set of names for the behaviour tests (the L3 package).

The legacy single-file main.py was used to prove these tests before the L3 move (0008.17).
"""

from types import ModuleType
from typing import Any


def load() -> dict[str, Any]:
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
        "wl_add": database.wl_add,
        "ADMINS": state.ADMINS,
        "ENABLED": state.ENABLED,
        "scam_score_and_hits": scam_domain.scam_score_and_hits,
        "_fingerprint": scam_domain._fingerprint,
        "parse_duration": moderation_domain.parse_duration,
    }
