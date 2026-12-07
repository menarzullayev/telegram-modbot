from pyrogram import filters
from pyrogram.types import Message

from telegram_modbot.infrastructure.state import ADMINS, ENABLED

enabled_f = filters.create(lambda _, __, m: bool(m.chat) and m.chat.id in ENABLED)


# ----------------------- Admin buyruqlar -----------------------
def is_admin(_: object, __: object, m: Message) -> bool:
    return bool(m.from_user and m.from_user.id in ADMINS)


admin_f = filters.create(is_admin)
