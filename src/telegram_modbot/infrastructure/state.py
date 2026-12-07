import asyncio

ADMINS: set[int] = set()


# ----------------------- Guruhlar (dinamik) -----------------------
ENABLED: set[int] = set()


_BG_TASKS: list[asyncio.Task[None]] = []
