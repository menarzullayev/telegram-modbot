"""Smoke tests for telegram_modbot.config."""

import os
import subprocess
import sys
from pathlib import Path

from telegram_modbot import config

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"


def test_credentials_come_from_environment() -> None:
    assert int(os.environ["MODBOT_API_ID"]) == config.API_ID
    assert os.environ["MODBOT_API_HASH"] == config.API_HASH
    assert os.environ["MODBOT_SESSION_STRING"] == config.SESSION_STRING


def test_thresholds_are_ordered() -> None:
    # The suspicious band [suspicious_low, threshold) must not be empty or inverted.
    assert 0 < config.DEFAULTS["suspicious_low"] < config.DEFAULTS["threshold"] <= 1


def test_refuses_to_start_without_credentials() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MODBOT_")}
    result = subprocess.run(
        [sys.executable, "-c", "import telegram_modbot.config"],
        cwd=ROOT,
        env={**env, "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
        check=False,
    )
    # Known gap: int("") raises ValueError before the RuntimeError guard runs. Only the exit code
    # is asserted here; the message is fixed in a separate change, not in the tooling PR.
    assert result.returncode != 0
