"""Entry point kept for Procfile, nixpacks and the Dockerfile: `python main.py`.

The code lives in src/telegram_modbot (layered package); this file only puts it on the path.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from telegram_modbot.runtime.main import main

if __name__ == "__main__":
    asyncio.run(main(check="--check" in sys.argv))
