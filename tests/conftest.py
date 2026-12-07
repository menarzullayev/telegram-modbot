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
