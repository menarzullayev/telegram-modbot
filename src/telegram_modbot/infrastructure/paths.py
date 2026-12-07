import os
import tempfile

DB_PATH = os.getenv("MOD_DB", "moderation.db")


# Temp kiritish joyi dinamik (TMP_DIR env).
TMP_DIR = os.getenv("TMP_DIR", "/tmp")  # noqa: S108  # shortcut: default only, TMP_DIR overrides


tempfile.tempdir = TMP_DIR


FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")
