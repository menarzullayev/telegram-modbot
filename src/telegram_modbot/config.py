# Sensitive config for modbot.
# Secret values are loaded from `.env` (not committed).

import json
import os

API_ID = int(os.getenv("MODBOT_API_ID", ""))
API_HASH = os.getenv("MODBOT_API_HASH", "")
SESSION_STRING = os.getenv("MODBOT_SESSION_STRING", "")

if not API_ID or not API_HASH or not SESSION_STRING:
    raise RuntimeError(
        "Missing MODBOT_API_ID / MODBOT_API_HASH / MODBOT_SESSION_STRING. "
        "Create /home/nsn/Telegram/modbot/.env."
    )

# Telegram target group and log channel (initial bootstrap).
# Full dinamik boshqarish: bu qiymatlar DB (moderation.db/settings) ga default sifatida tushiriladi.
TARGET_CHAT_ID = os.getenv("TARGET_CHAT_ID", "")
LOG_CHANNEL_ID = os.getenv("LOG_CHANNEL_ID", "")

# Moderation thresholds and behavior.
DEFAULTS = {
    "threshold": 0.45,  # >= shu  -> NSFW -> o'chirish + ban
    "suspicious_low": 0.30,  # [0.30, 0.45) -> o'chirish + admin signal (BAN YO'Q)
    "video_frames": 15,  # videoda nechta kadr (admin sozlaydi)
    "check_video": 1,  # 1=video tekshiriladi
    "warn_limit": 3,  # nechta /warn dan keyin avto-ban
}

# NudeNet explicit class allowlist.
EXPLICIT = {
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "FEMALE_BREAST_EXPOSED",
    "MALE_BREAST_EXPOSED",
    "BUTTOCKS_EXPOSED",
    "ANUS_EXPOSED",
    "FEET_EXPOSED",
    "BELLY_EXPOSED",
    "ARMPITS_EXPOSED",
}

# Model fayllar yo'llari.
# Deploy qilinayotgan joyga mos bo'lishi uchun relative (default) ishlatiladi.
MODELS_DIR = os.getenv("MODELS_DIR", "models")  # ./models (WorkingDirectory ichidan)
NUDENET_ONNX_PATH = os.path.join(MODELS_DIR, "nudenet", "320n.onnx")

# NudeNet uchun explicit label allowlist.
# Env format: EXPLICIT_LABELS_JSON='["FEMALE_GENITALIA_EXPOSED", "..."]'
_EXPLICIT_JSON = os.getenv("EXPLICIT_LABELS_JSON", "")
if _EXPLICIT_JSON:
    EXPLICIT = set(json.loads(_EXPLICIT_JSON))
if not _EXPLICIT_JSON:
    # Fallback: agar env berilmasa, oldingi default allowlist ishlaydi.
    # Bu keyinchalik env bilan to'liq override qilinadi.
    pass

# Monitoring (0008.11): both are off when unset. Values are never logged.
HC_PING_KEY = os.getenv("HC_PING_KEY", "")
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
ENVIRONMENT = os.getenv("ENVIRONMENT", "dev")
