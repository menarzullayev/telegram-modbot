from pyrogram import Client
from pyrogram.enums import ParseMode

from telegram_modbot.config import API_HASH, API_ID, SESSION_STRING


# ----------------------- Client -----------------------
def known_id(value: int | None) -> int:
    """Telegram sends the id on these objects; the stubs type it Optional."""
    if value is None:
        raise RuntimeError("unexpected None from Telegram")
    return value


app = Client(
    "modbot",
    api_id=API_ID,
    api_hash=API_HASH,
    session_string=SESSION_STRING,
    in_memory=True,
    parse_mode=ParseMode.HTML,
)
