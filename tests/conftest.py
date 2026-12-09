"""Test setup: dummy Telegram credentials so that `config` can be imported.

The values are fake; no test talks to Telegram or loads the NudeNet model.
"""

import os

os.environ.setdefault("MODBOT_API_ID", "12345")
os.environ.setdefault("MODBOT_API_HASH", "test-api-hash")
os.environ.setdefault("MODBOT_SESSION_STRING", "test-session-not-real")

# Characterization tests use a throwaway SQLite file (paths.DB_PATH is read at import).
import tempfile as _tempfile

os.environ.setdefault("MOD_DB", os.path.join(_tempfile.mkdtemp(prefix="modbot-test-"), "mod.db"))

import pytest  # imported after the environment setup above
from hypothesis import HealthCheck, settings

settings.register_profile(
    "ci",
    max_examples=50,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))


@pytest.fixture(autouse=True)
def _drop_db_engines() -> object:
    """Engines hold connections bound to the event loop of the test that created them."""
    yield
    from telegram_modbot.infrastructure import database

    database.reset_engines()
