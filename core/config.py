"""Конфігурація, константи та логування."""

import json
import logging
import os
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# ==================================================
# PATHS
# ==================================================

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "icons"
CONFIG_PATH = ROOT / "config.json"
HOLIDAYS_PATH = ROOT / "holidays.json"
STATE_PATH = ROOT / "state.json"

(ROOT / "logs").mkdir(parents=True, exist_ok=True)
ICON_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT / ".env", override=True)

TOKEN = os.getenv("DISCORD_BOT_TOKEN")

# ==================================================
# LOGGING
# ==================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            ROOT / "logs" / "bot.log",
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8"
        )
    ]
)

log = logging.getLogger("HlibCommunityAutoIcon")

VERSION = "2.0.1"

# ==================================================
# CONFIG.JSON
# ==================================================

if not CONFIG_PATH.exists():
    raise SystemExit(
        "Немає config.json. Скопіюй config.json.example у config.json"
    )

CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

SERVER_NAME = CONFIG.get("server_name", "Хліб Community")
GUILD_ID = int(CONFIG["guild_id"])
ROLE_ID = int(CONFIG["role_id"])
CHANNEL_ID = int(CONFIG["anniversary_channel_id"])
HOLIDAY_CHANNEL_ID = int(CONFIG.get("holiday_channel_id") or CHANNEL_ID)
HOLIDAY_POST_HOUR = int(CONFIG.get("holiday_post_hour", 9))

ANNIVERSARY_CHECK_SECONDS = int(CONFIG.get("anniversary_check_seconds", 900))
ICON_CHECK_SECONDS = int(CONFIG.get("icon_check_seconds", 60))

if not all((GUILD_ID, ROLE_ID, CHANNEL_ID)):
    raise SystemExit(
        "Заповни guild_id, role_id та anniversary_channel_id у config.json (замість 0)"
    )

try:
    TZ = ZoneInfo(CONFIG.get("timezone", "Europe/Kyiv"))
except Exception:
    raise SystemExit(
        f"Невірний часовий пояс у config.json: {CONFIG.get('timezone')!r}"
    )

SERVER_CREATED = date.fromisoformat(CONFIG["server_created"])

try:
    _bm, _bd = map(int, CONFIG["user_birthday"].split("-")[-2:])
    date(2000, _bm, _bd)
    CREATOR_BIRTHDAY = (_bm, _bd)
except (KeyError, ValueError, AttributeError, TypeError):
    CREATOR_BIRTHDAY = None

# ==================================================
# NAMES
# ==================================================

MONTH_NAMES = [
    "January", "February", "March",
    "April", "May", "June",
    "July", "August", "September",
    "October", "November", "December"
]

MONTH_NAMES_UA = [
    "Січень", "Лютий", "Березень",
    "Квітень", "Травень", "Червень",
    "Липень", "Серпень", "Вересень",
    "Жовтень", "Листопад", "Грудень"
]
