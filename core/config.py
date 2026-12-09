"""
Central configuration loaded from environment variables.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig")

_db = Path(os.getenv("DB_PATH", "quest_bot.db"))
DB_PATH: str = str(_db if _db.is_absolute() else BASE_DIR / _db)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "discord/1.0.9236 Chrome/138.0.7204.251 "
    "Electron/37.6.0 Safari/537.36"
)

ANDROID_USER_AGENT = "Discord-Android/316011;RNA"

DEBUG: bool = os.getenv("DEBUG", "0") == "1"

DISCORD_RPC: bool = os.getenv("DISCORD_RPC", "1") != "0"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


ALL_QUESTS_DELAY: int = _int_env("ALL_QUESTS_DELAY", 15)
PROGRESS_SYNC_EVERY: int = _int_env("PROGRESS_SYNC_EVERY", 300)
VIDEO_MAX_FUTURE: int = _int_env("VIDEO_MAX_FUTURE", 5)

CATALOG_TTL: int = _int_env("CATALOG_TTL", 900)
CATALOG_MIN_GAP: int = _int_env("CATALOG_MIN_GAP", 30)
CATALOG_BACKOFF: int = _int_env("CATALOG_BACKOFF", 90)
