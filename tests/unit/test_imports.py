"""Every module of the L3 package imports (catches import cycles and missing names)."""

import importlib
import pkgutil

import pytest

import telegram_modbot

MODULES = sorted(
    m.name for m in pkgutil.walk_packages(telegram_modbot.__path__, "telegram_modbot.")
)


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODBOT_API_ID", "12345")
    monkeypatch.setenv("MODBOT_API_HASH", "test-api-hash")
    monkeypatch.setenv("MODBOT_SESSION_STRING", "test-session-not-real")
    importlib.import_module(name)
