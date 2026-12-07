"""Test setup: dummy Telegram credentials so that `config` can be imported.

The values are fake; no test talks to Telegram or loads the NudeNet model.
"""

import os

os.environ.setdefault("MODBOT_API_ID", "12345")
os.environ.setdefault("MODBOT_API_HASH", "test-api-hash")
os.environ.setdefault("MODBOT_SESSION_STRING", "test-session-not-real")
