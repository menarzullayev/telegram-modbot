# Sensitive config for modbot.
# Secret values are loaded from `.env` (not committed).

import os

API_ID = int(os.getenv("MODBOT_API_ID", ""))
API_HASH = os.getenv("MODBOT_API_HASH", "")
SESSION_STRING = os.getenv("MODBOT_SESSION_STRING", "")

if not API_ID or not API_HASH or not SESSION_STRING:
    raise RuntimeError(
        "Missing MODBOT_API_ID / MODBOT_API_HASH / MODBOT_SESSION_STRING. "
        "Create /home/nsn/Telegram/modbot/.env."
    )

# Telegram target group and log channel.
TARGET = -1001189280641  # @uzdevcommunity
LOG_CHANNEL = -1002773684539  # log kanal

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

# Model fayllar yo'llari (modbot/models ichida).
NUDENET_ONNX_PATH = "/home/nsn/Telegram/modbot/models/nudenet/320n.onnx"

