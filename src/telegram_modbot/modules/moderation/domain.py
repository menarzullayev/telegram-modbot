import re

from pyrogram.enums import ChatMemberStatus
from pyrogram.types import ChatPermissions

CMDS = [
    "modhelp",
    "threshold",
    "suspicious_low",
    "frames",
    "video",
    "warn_limit",
    "whitelist",
    "modstats",
    "groups",
    "delhere",
]


# ----------------------- Manual moderatsiya buyruqlari -----------------------
MODCMDS = ["ban", "unban", "kick", "mute", "unmute", "warn"]


MUTED = ChatPermissions(
    can_send_messages=False,
    can_send_media_messages=False,
    can_send_other_messages=False,
    can_add_web_page_previews=False,
)


UNMUTED = ChatPermissions(
    can_send_messages=True,
    can_send_media_messages=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
)


def parse_duration(s: str) -> int | None:
    m = re.fullmatch(r"(\d+)([smhd])", (s or "").lower())
    if not m:
        return None
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


# ===================== ANALITIKA =====================
# Faqat metadata yoziladi: chat_id, user_id, vaqt, xabar turi, matn UZUNLIGI.
# Xabar MAZMUNI hech qachon saqlanmaydi. Faqat oldinga (backfill yo'q).
GONE_STATUS = {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}
