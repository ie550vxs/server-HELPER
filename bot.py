import asyncio
import json
import logging
import os
import re
import time

from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from logging.handlers import RotatingFileHandler

import discord
from discord.ext import commands, tasks
from discord import app_commands
from dotenv import load_dotenv

# ==================================================
# CONFIGURATION
# ==================================================

ROOT = Path(__file__).resolve().parent
ICON_DIR = ROOT / "icons"

(ROOT / "logs").mkdir(parents=True, exist_ok=True)
ICON_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT / ".env", override=True)

TOKEN = os.getenv("DISCORD_BOT_TOKEN")

CONFIG_PATH = ROOT / "config.json"
HOLIDAYS_PATH = ROOT / "holidays.json"

if not CONFIG_PATH.exists():
    raise SystemExit(
        "Немає config.json. Скопіюй config.json.example у config.json"
    )

CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

GUILD_ID = int(CONFIG["guild_id"])
ROLE_ID = int(CONFIG["role_id"])
CHANNEL_ID = int(CONFIG["anniversary_channel_id"])
HOLIDAY_CHANNEL_ID = int(CONFIG.get("holiday_channel_id") or CHANNEL_ID)
HOLIDAY_POST_HOUR = int(CONFIG.get("holiday_post_hour", 9))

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

STATE_PATH = ROOT / "state.json"
STATE_LOCK = asyncio.Lock()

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

# ==================================================
# STATE SYSTEM
# ==================================================

def _load_state():
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        log.error("state.json is corrupt, backing it up")
        STATE_PATH.replace(STATE_PATH.with_suffix(".corrupt"))
        return {}

async def read_state():
    async with STATE_LOCK:
        return _load_state()

async def update_state(**changes):
    """Atomic read-modify-write."""
    async with STATE_LOCK:
        state = _load_state()
        state.update(changes)
        tmp = STATE_PATH.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(state, ensure_ascii=False, indent="\t") + "\n",
            encoding="utf-8"
        )
        tmp.replace(STATE_PATH)
        return state

# ==================================================
# ROLE CHECK
# ==================================================

def has_required_role(member: discord.Member) -> bool:
    return any(
        role.id == ROLE_ID
        for role in member.roles
    )

# ==================================================
# ICON TIME CONFIGURATION
# ==================================================

PERIODS = {
    "morning": "🌅 Ранок",
    "day": "☀️ День",
    "evening": "🌇 Вечір",
    "night": "🌙 Ніч"
}

DEFAULT_CUSTOM_TIMES = {
    "morning": "08:00",
    "day": "12:00",
    "evening": "17:00",
    "night": "22:00"
}

DEFAULT_SUMMER_TIMES = {
    "morning": "06:00",
    "day": "12:00",
    "evening": "16:00",
    "night": "20:00"
}

DEFAULT_WINTER_TIMES = {
    "morning": "08:00",
    "day": "12:00",
    "evening": "16:30",
    "night": "20:00"
}

def is_summer_time(now):
    return bool(now.dst())

def utc_label(now):
    minutes = int(now.utcoffset().total_seconds() // 60)

    sign = "+" if minutes >= 0 else "-"
    hours, mins = divmod(abs(minutes), 60)

    return f"UTC{sign}{hours}" + (f":{mins:02d}" if mins else "")

def time_to_minutes(value):
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute

def get_period_from_schedule(now, schedule):
    current_minutes = now.hour * 60 + now.minute

    ordered = sorted(
        (
            (period, time_to_minutes(value))
            for period, value in schedule.items()
        ),
        key=lambda item: item[1]
    )

    result = ordered[-1][0]

    for period, minutes in ordered:
        if current_minutes >= minutes:
            result = period

    return result

def get_icon_period(now, state=None):
    """Вибирає сезонний розклад в автоматичному або ручному режимі."""
    state = state or {}
    season_mode = state.get("season_mode", "auto")

    if season_mode == "summer":
        schedule = state.get("summer_times", DEFAULT_SUMMER_TIMES)
    elif season_mode == "winter":
        schedule = state.get("winter_times", DEFAULT_WINTER_TIMES)
    elif is_summer_time(now):
        schedule = state.get("summer_times", DEFAULT_SUMMER_TIMES)
    else:
        schedule = state.get("winter_times", DEFAULT_WINTER_TIMES)

    return get_period_from_schedule(now, schedule)

def resolve_active_period(now, state):
    if state.get("timezone_mode", "on") == "off":
        return get_period_from_schedule(
            now,
            state.get("custom_times", DEFAULT_CUSTOM_TIMES)
        )
    return get_icon_period(now, state)

def validate_schedule(values):
    """Перевіряє чотири значення часу у форматі HH:MM."""
    required = ("morning", "day", "evening", "night")
    parsed = {}

    for period in required:
        value = values.get(period)
        if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value, re.ASCII):
            raise ValueError("Час має бути у форматі HH:MM.")

        hour, minute = map(int, value.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Година має бути від 00 до 23, хвилини — від 00 до 59.")

        parsed[period] = hour * 60 + minute

    if len(set(parsed.values())) != 4:
        raise ValueError("Час кожного періоду має бути різним.")

    return {period: values[period] for period in required}

def current_season(now, state=None):
    """Повертає сезон, який зараз використовується."""
    state = state or {}
    mode = state.get("season_mode", "auto")
    if mode in ("summer", "winter"):
        return mode
    return "summer" if is_summer_time(now) else "winter"

def get_icon_path(now, period, month_override=None):
    month_num = month_override or now.month
    month_name = MONTH_NAMES[month_num - 1]

    return (
        ICON_DIR
        / f"{month_num:02d}_{month_name}_{period}.png"
    )

# ==================================================
# ICON FILE TEST
# ==================================================

def find_missing_icons():
    """Повертає список лише тих іконок, яких немає."""

    missing = []

    for month_number, month_name in enumerate(MONTH_NAMES, start=1):
        for period in PERIODS:
            filename = f"{month_number:02d}_{month_name}_{period}.png"

            if not (ICON_DIR / filename).is_file():
                missing.append(filename)

    return missing

# ==================================================
# CHANGE SERVER ICON
# ==================================================

async def get_target_guild():
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        try:
            guild = await bot.fetch_guild(GUILD_ID)
        except Exception:
            log.exception("Could not find guild")
            return None
    return guild

async def apply_guild_icon_bytes(icon_data: bytes):
    guild = await get_target_guild()
    if guild is None:
        return False

    try:
        await guild.edit(icon=icon_data)
        return True
    except discord.Forbidden:
        log.error("Bot does not have Manage Server permission")
        return False
    except discord.HTTPException as exc:
        log.error("Discord rejected icon change (rate limit or invalid image): %s", exc)
        return False
    except Exception:
        log.exception("Could not change server icon")
        return False

async def change_server_icon(period, now=None):
    now = now or datetime.now(TZ)
    icon_path = get_icon_path(now, period)

    if not icon_path.exists():
        log.error("Icon not found: %s", icon_path)
        return False

    icon_data = icon_path.read_bytes()
    if not await apply_guild_icon_bytes(icon_data):
        return False

    await update_state(
        current_icon_period=period,
        current_icon_key=f"{now.year}-{now.month:02d}-{period}",
        override_until=None,
        override_label=None
    )

    log.info("Server icon changed: %s", period)
    return True

# ==================================================
# AUTOMATIC ICON UPDATE
# ==================================================

ICON_LOCK = asyncio.Lock()
_icon_retry_at = 0.0

async def update_auto_icon(force=False, ignore_same_key=False):
    global _icon_retry_at

    async with ICON_LOCK:
        state = await read_state()
        now = datetime.now(TZ)

        override_until_raw = state.get("override_until")

if override_until_raw:
try:
override_until = datetime.fromisoformat(override_until_raw)
if now < override_until:
return False
log.info("Temporary icon override expired, reverting to schedule")
ignore_same_key = True
except ValueError:
pass
period = resolve_active_period(now, state)
current_key = f"{now.year}-{now.month:02d}-{period}"
if not ignore_same_key and state.get("current_icon_key") == current_key:
return False
if not force and time.monotonic() < _icon_retry_at:
return False
if not await change_server_icon(period, now):
_icon_retry_at = time.monotonic() + 600
return False
return True

==================================================


ORTHODOX EASTER


==================================================

def easter_sunday(year):
a = year % 4
b = year % 7
c = year % 19
d = (19 * c + 15) % 30
e = (2 * a + 4 * b - d + 34) % 7
month = (d + e + 114) // 31
day = (d + e + 114) % 31 + 1
julian_date = date(year, month, day)
offset = year // 100 - year // 400 - 2
return julian_date + timedelta(days=offset)

==================================================


HOLIDAYS


==================================================

DEFAULT_HOLIDAYS = {
"01-01": {
"title": "✨ Новий рік",
"greeting": "🎆 З Новим роком, Хліб Community!\n\nНехай новий рік принесе мир, сили, круті моменти та ще більше теплих вечорів на нашому сервері! ✨"
},
"02-14": {
"title": "💌 День святого Валентина",
"greeting": "💌 З Днем святого Валентина, Хліб Community!\n\nБережіть тих, хто поруч, даруйте тепло та гарний настрій одне одному! ❤️"
},
"03-08": {
"title": "🌸 8 Березня",
"greeting": "🌸 Зі святом весни та 8 Березня, Хліб Community!\n\nБажаємо чарівним учасницям нашого сервера натхнення, посмішок, затишку та здійснення мрій! 💐"
},
"04-01": {
"title": "🤡 День сміху",
"greeting": "🤡 З 1 квітня, Хліб Community!\n\nСьогодні офіційно дозволено жартувати, але не забувайте перевіряти спину! 😄"
},
"08-24": {
"title": "🇺🇦 День Незалежності України",
"greeting": "🇺🇦 З Днем Незалежності України, Хліб Community!\n\nСили, єдності, незламності та якнайшвидшої перемоги і миру нашій країні! 💙💛"
},
"10-01": {
"title": "🛡️ День захисників і захисниць України",
"greeting": "🛡️ З Днем захисників і захисниць України!\n\nДякуємо кожному та кожній, хто боронить нашу землю та дає нам можливість жити й спілкуватися! 🇺🇦"
},
"10-31": {
"title": "🎃 Halloween",
"greeting": "🎃 Happy Halloween, Хліб Community!\n\nНехай цей вечір буде атмосферним, загадковим і веселим! 👻🕯️"
},
"12-06": {
"title": "🎅 День Святого Миколая",
"greeting": "🎅 З Днем Святого Миколая, Хліб Community!\n\nНехай під подушкою знайдеться щось приємне, а в серці панують радість і дива! ✨"
},
"12-25": {
"title": "🎄 Різдво Христове",
"greeting": "🎄 З Різдвом Христовим, Хліб Community!\n\nНехай у ваших домівках панують затишок, тепло, злагода та мир! ✨"
},
"12-31": {
"title": "🥂 Прийдешній Новий рік",
"greeting": "🥂 З прийдешнім Новим роком, Хліб Community!\n\nДякуємо, що провели цей рік разом із нами. Нехай наступний рік принесе лише добрі новини! 🎆"
},
"easter": {
"title": "🐣 Великдень",
"greeting": "🐣 Христос Воскрес! Зі світлим святом Великодня, Хліб Community!\n\nМиру, добра, родинного тепла та смачної паски кожному! 🌿"
},
"creator_birthday": {
"title": "🎂 День народження засновника сервера",
"greeting": "🎂 Сьогодні день народження засновника сервера Хліб Community!\n\nВітаємо зі святом, бажаємо натхнення, крутих ідей та мирного неба! 🎉"
}
}
def load_holidays():
if not HOLIDAYS_PATH.exists():
HOLIDAYS_PATH.write_text(
json.dumps(DEFAULT_HOLIDAYS, ensure_ascii=False, indent="\t") + "\n",
encoding="utf-8"
)
return DEFAULT_HOLIDAYS
try:
return json.loads(HOLIDAYS_PATH.read_text(encoding="utf-8"))
except Exception:
log.exception("Failed to read holidays.json, using defaults")
return DEFAULT_HOLIDAYS
def holiday_info_for(today):
"""Повертає (ключ_свята, назва_для_команди, текст_привітання_в_канал)."""
if today == date(today.year, 6, 29):
return (
"server_birthday",
"🍞 День народження Хліб Community",
None
)
holidays = load_holidays()
if CREATOR_BIRTHDAY and (today.month, today.day) == CREATOR_BIRTHDAY:
entry = holidays.get("creator_birthday")
if entry:
return ("creator_birthday", entry["title"], entry.get("greeting"))
if today == easter_sunday(today.year):
entry = holidays.get("easter")
if entry:
return ("easter", entry["title"], entry.get("greeting"))
date_key = f"{today.month:02d}-{today.day:02d}"
entry = holidays.get(date_key)
if entry:
return (date_key, entry["title"], entry.get("greeting"))
return None
def holiday_for(today):
info = holiday_info_for(today)
return info[1] if info else None

==================================================


ANNIVERSARY SYSTEM


==================================================

def years_old(today):
return (
today.year
- SERVER_CREATED.year
- (
(today.month, today.day)
< (SERVER_CREATED.month, SERVER_CREATED.day)
)
)
def year_word(n):
if n % 10 == 1 and n % 100 != 11:
return "рік"
if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
return "роки"
return "років"
def anniversary_message(years):
return (
f"🍞 Хліб Community\n\n"
f"🎉 Нашому серверу вже {years} {year_word(years)}!\n\n"
f"Дата створення: {SERVER_CREATED:%d.%m.%Y}\n\n"
f"Дякуємо, що ви з нами!"
)

==================================================


SECURITY TREE


==================================================

class RestrictedTree(app_commands.CommandTree):
async def interaction_check(self, interaction):
if interaction.guild_id != GUILD_ID:
await interaction.response.send_message(
"⛔ Цей бот працює тільки на сервері Хліб Community.",
ephemeral=True
)
return False
if not isinstance(interaction.user, discord.Member):
await interaction.response.send_message(
"❌ Не вдалося перевірити твої ролі.",
ephemeral=True
)
return False
if not has_required_role(interaction.user):
await interaction.response.send_message(
"🔒 У тебе немає потрібної ролі для використання команд.",
ephemeral=True
)
return False
return True
async def on_error(self, interaction, error):
if isinstance(error, app_commands.CommandOnCooldown):
msg = f"⏳ Спробуй ще раз через {error.retry_after:.0f} с."
elif isinstance(error, app_commands.MissingPermissions):
msg = "🔒 Потрібен дозвіл Manage Server."
else:
log.error("Command error", exc_info=error)
msg = "❌ Сталася помилка."
if interaction.response.is_done():
await interaction.followup.send(msg, ephemeral=True)
else:
await interaction.response.send_message(msg, ephemeral=True)

==================================================


BOT


==================================================

class HlibBot(commands.Bot):
def init(self):
intents = discord.Intents.none()
intents.guilds = True
super().init(
command_prefix="!",
intents=intents,
tree_cls=RestrictedTree
)
async def setup_hook(self):
log.info("[START 1/5] setup_hook запущено")
try:
log.info("[START 2/5] Перевіряю та оновлюю state.json і holidays.json")
await initialize_persistent_state()
load_holidays()
log.info("[START 2/5] Конфігураційні файли готові")
guild = discord.Object(id=GUILD_ID)
self.tree.copy_global_to(guild=guild)
log.info("[START 3/5] Починаю синхронізацію команд із сервером %s", GUILD_ID)
try:
synced = await asyncio.wait_for(
self.tree.sync(guild=guild),
timeout=90
)
except asyncio.TimeoutError:
log.error("[ERROR] Discord не відповів на синхронізацію команд за 90 секунд")
raise
log.info("[START 4/5] Синхронізовано команд: %s", len(synced))
self.anniversary_loop.start()
self.icon_loop.start()
log.info("[START 5/5] Фонові цикли запущено. Очікую підключення до Discord...")
except Exception:
log.exception("[FATAL] Помилка під час setup_hook")
raise
async def on_ready(self):
log.info("[READY] Бот успішно підключився до Discord")
log.info(
"Logged in as %s (%s)",
self.user,
self.user.id
)
for guild in list(self.guilds):
if guild.id != GUILD_ID:
log.warning(
"Leaving unauthorized guild: %s",
guild.id
)
try:
await guild.leave()
except Exception:
log.exception(
"Could not leave guild %s",
guild.id
)
async def on_guild_join(self, guild):
if guild.id != GUILD_ID:
log.warning(
"Joined unauthorized guild %s. Leaving.",
guild.id
)
try:
await guild.leave()
except Exception:
log.exception(
"Could not leave guild %s",
guild.id
)
# ==================================================
# ANNIVERSARY & HOLIDAY LOOP
# ==================================================
@tasks.loop(
seconds=int(CONFIG.get("anniversary_check_seconds", 900))
)
async def anniversary_loop(self):
try:
await self.update_anniversary()
await self.update_holiday_greeting()
except Exception:
log.exception("Anniversary/Holiday update failed")
@anniversary_loop.before_loop
async def before_anniversary_loop(self):
await self.wait_until_ready()
# ==================================================
# ICON LOOP
# ==================================================
@tasks.loop(seconds=int(CONFIG.get("icon_check_seconds", 60)))
async def icon_loop(self):
try:
await update_auto_icon()
except Exception:
log.exception("Auto icon update failed")
@icon_loop.before_loop
async def before_icon_loop(self):
await self.wait_until_ready()
# ==================================================
# ANNIVERSARY & HOLIDAY MESSAGES
# ==================================================
async def send_to_guild_channel(self, channel_id: int, content: str):
channel = self.get_channel(channel_id)
if channel is None:
channel = await self.fetch_channel(channel_id)
if not hasattr(channel, "guild"):
raise RuntimeError("Target channel is not a guild channel")
if channel.guild.id != GUILD_ID:
raise RuntimeError("Target channel belongs to another server")
return await channel.send(content)
async def update_anniversary(self):
today = datetime.now(TZ).date()
years = years_old(today)
if years < 1:
return
state = await read_state()
if (
state.get("anniversary_years") == years
and state.get("anniversary_message_id")
):
return
content = anniversary_message(years)
msg = await self.send_to_guild_channel(CHANNEL_ID, content)
await update_state(
anniversary_years=years,
anniversary_message_id=msg.id
)
async def update_holiday_greeting(self):
now = datetime.now(TZ)
if now.hour < HOLIDAY_POST_HOUR:
return
info = holiday_info_for(now.date())
if not info or not info[2]:
return
holiday_key, _, greeting_text = info
today_str = now.date().isoformat()
state = await read_state()
if state.get("last_holiday_posted_date") == today_str:
return
await self.send_to_guild_channel(HOLIDAY_CHANNEL_ID, greeting_text)
await update_state(
last_holiday_posted_date=today_str,
last_holiday_key=holiday_key
)
log.info("Posted holiday greeting: %s", holiday_key)

==================================================


CREATE BOT


==================================================

bot = HlibBot()
async def initialize_persistent_state():
"""Додає нові параметри, не стираючи старі збережені дані."""
state = await read_state()
defaults = {
"state_version": 3,
"season_mode": "auto",
"summer_times": DEFAULT_SUMMER_TIMES,
"winter_times": DEFAULT_WINTER_TIMES
}
missing = {key: value for key, value in defaults.items() if key not in state}
if missing:
await update_state(**missing)

==================================================


STATUS


==================================================

@bot.tree.command(
name="status",
description="Стан бота та поточний час"
)
async def status(interaction: discord.Interaction):
now = datetime.now(TZ)
state = await read_state()
legacy_mode = state.get("timezone_mode", "on")
season_mode = state.get("season_mode", "auto")
active_season = current_season(now, state)
if legacy_mode == "off":
mode_text = "Старий власний розклад"
elif season_mode == "auto":
mode_text = "Автоматичне визначення літа/зими"
elif season_mode == "summer":
mode_text = "Ручний режим: літо"
else:
mode_text = "Ручний режим: зима"
if legacy_mode == "off":
active_schedule = state.get("custom_times", DEFAULT_CUSTOM_TIMES)
elif active_season == "summer":
active_schedule = state.get("summer_times", DEFAULT_SUMMER_TIMES)
else:
active_schedule = state.get("winter_times", DEFAULT_WINTER_TIMES)
season_label = "Літо ☀️" if active_season == "summer" else "Зима ❄️"
override_line = ""
override_until_raw = state.get("override_until")
if override_until_raw:
try:
override_until = datetime.fromisoformat(override_until_raw)
if now < override_until:
label = state.get("override_label") or "Подія"
override_line = (
f"\n🎭 Тимчасова іконка: {label} "
f"(до {override_until:%d.%m %H:%M})"
)
except ValueError:
pass
await interaction.response.send_message(
f"🟢 HlibCommunity AutoIcon 3.0\n\n"
f"🍞 Сервер: Хліб Community\n"
f"🕒 {TZ.key}: {now:%d.%m.%Y %H:%M:%S}\n"
f"🌍 Режим: {mode_text}\n"
f"🌦️ Активний сезон: {season_label}\n"
f"🕰️ Розклад: ранок {active_schedule['morning']}, день {active_schedule['day']}, "
f"вечір {active_schedule['evening']}, ніч {active_schedule['night']}"
f"{override_line}\n"
f"🔒 Перевірка ролі: активна\n"
f"📡 Статус: працює",
ephemeral=True
)

==================================================


BIRTHDAY / HOLIDAYS


==================================================

@bot.tree.command(
name="birthday",
description="Показати свята сьогодні"
)
async def birthday(interaction: discord.Interaction):
today = datetime.now(TZ).date()
holiday = holiday_for(today)
message = f"📅 Сьогодні: {today:%d.%m.%Y}\n"
if holiday:
message += f"🎉 {holiday}"
else:
message += "Сьогодні немає свята з календаря бота."
await interaction.response.send_message(
message,
ephemeral=True
)

==================================================


ANNIVERSARY COMMAND


==================================================

@bot.tree.command(
name="anniversary",
description="Показати вік сервера Хліб Community"
)
async def anniversary(interaction: discord.Interaction):
today = datetime.now(TZ).date()
years = years_old(today)
if years < 1:
return await interaction.response.send_message(
"Сервер ще не відсвяткував перший рік.",
ephemeral=True
)
await interaction.response.send_message(
anniversary_message(years),
ephemeral=True
)

==================================================


ICON TEST & PREVIEW & REFRESH & OVERRIDE


==================================================

@bot.tree.command(
name="icon-test",
description="Перевірити, яких іконок не вистачає"
)
async def icon_test(interaction: discord.Interaction):
missing = find_missing_icons()
total = len(MONTH_NAMES) * len(PERIODS)
if not missing:
embed = discord.Embed(
title="✅ Перевірка іконок завершена",
description=(
f"Усі {total} іконок знайдено!\n"
"Відсутніх файлів немає."
),
color=discord.Color.green()
)
else:
missing_text = "\n".join(
f"{filename}"
for filename in missing
)
embed = discord.Embed(
title="❌ Не вистачає іконок",
description=missing_text,
color=discord.Color.red()
)
embed.set_footer(
text=f"Відсутніх файлів: {len(missing)} з {total}"
)
await interaction.response.send_message(
embed=embed,
ephemeral=True
)
@bot.tree.command(
name="icon-preview",
description="Переглянути поточну або обрану іконку в приватному повідомленні"
)
@app_commands.describe(
month="Номер місяця (1–12). Залиш порожнім для поточного",
period="Частина доби. Залиш порожнім для поточної"
)
@app_commands.choices(
month=[
app_commands.Choice(name=f"{idx:02d} — {name}", value=idx)
for idx, name in enumerate(MONTH_NAMES_UA, start=1)
],
period=[
app_commands.Choice(name="🌅 Ранок", value="morning"),
app_commands.Choice(name="☀️ День", value="day"),
app_commands.Choice(name="🌇 Вечір", value="evening"),
app_commands.Choice(name="🌙 Ніч", value="night")
]
)
async def icon_preview(
interaction: discord.Interaction,
month: app_commands.Choice[int] | None = None,
period: app_commands.Choice[str] | None = None
):
now = datetime.now(TZ)
state = await read_state()
target_month = month.value if month else now.month
target_period = period.value if period else resolve_active_period(now, state)
icon_path = get_icon_path(now, target_period, month_override=target_month)
if not icon_path.is_file():
return await interaction.response.send_message(
f"❌ Файл {icon_path.name} не знайдено у папці icons/.",
ephemeral=True
)
file = discord.File(icon_path, filename=icon_path.name)
await interaction.response.send_message(
content=(
f"🖼️ Попередній перегляд іконки\n"
f"Файл: {icon_path.name}\n"
f"Місяць: {MONTH_NAMES_UA[target_month - 1]} | Період: {PERIODS[target_period]}"
),
file=file,
ephemeral=True
)
@bot.tree.command(
name="icon-refresh",
description="Примусово оновити іконку сервера за поточним розкладом"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 600.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def icon_refresh(interaction: discord.Interaction):
await interaction.response.defer(ephemeral=True)
now = datetime.now(TZ)
state = await read_state()
period = resolve_active_period(now, state)
icon_path = get_icon_path(now, period)
if not icon_path.is_file():
return await interaction.followup.send(
f"❌ Не вдалося оновити: файл {icon_path.name} відсутній у папці icons/.",
ephemeral=True
)
success = await update_auto_icon(force=True, ignore_same_key=True)
if success:
await interaction.followup.send(
f"✅ Іконку сервера примусово оновлено!\n"
f"Файл: {icon_path.name} ({PERIODS[period]})\n"
f"(Якщо діяла тимчасова іконка /icon-override, її скасовано.)",
ephemeral=True
)
else:
await interaction.followup.send(
"⚠️ Не вдалося змінити іконку. Можливо, Discord тимчасово обмежив зміну аватара сервера (рейт-ліміт) або бракує прав Manage Server.",
ephemeral=True
)
@bot.tree.command(
name="icon-override",
description="Поставити тимчасову іконку на подію (на певну кількість годин)"
)
@app_commands.describe(
image="Файл зображення (PNG, JPG або WEBP)",
hours="На скільки годин поставити (від 0.5 до 168)",
reason="Назва події (необов'язково)"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 600.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def icon_override(
interaction: discord.Interaction,
image: discord.Attachment,
hours: app_commands.Range[float, 0.5, 168.0],
reason: str | None = None
):
allowed_types = ("image/png", "image/jpeg", "image/webp")
if image.content_type and not any(image.content_type.startswith(t) for t in allowed_types):
return await interaction.response.send_message(
"❌ Підтримуються лише зображення формату PNG, JPG або WEBP.",
ephemeral=True
)
if image.size > 8 * 1024 * 1024:
return await interaction.response.send_message(
"❌ Розмір файлу завеликий (максимум 8 МБ).",
ephemeral=True
)
await interaction.response.defer(ephemeral=True)
try:
icon_data = await image.read()
except Exception:
return await interaction.followup.send(
"❌ Не вдалося завантажити прикріплений файл.",
ephemeral=True
)
if not await apply_guild_icon_bytes(icon_data):
return await interaction.followup.send(
"⚠️ Discord відхилив зміну іконки (можливий рейт-ліміт на зміну аватара або непідтримуваний файл).",
ephemeral=True
)
now = datetime.now(TZ)
until = now + timedelta(hours=float(hours))
label = (reason or "Подія сервера").strip()[:60]
await update_state(
override_until=until.isoformat(),
override_label=label,
current_icon_key="override"
)
log.info("Temporary icon override applied until %s (%s)", until.isoformat(), label)
await interaction.followup.send(
f"🎭 Тимчасову іконку встановлено!\n\n"
f"📌 Подія: {label}\n"
f"⏳ Діє до: {until:%d.%m.%Y %H:%M} ({TZ.key})\n\n"
f"Після завершення цього часу бот автоматично поверне сезонну іконку за розкладом.\n"
f"Для дострокового повернення використай /icon-refresh.",
ephemeral=True
)

==================================================


SEASON COMMANDS


==================================================

@bot.tree.command(
name="season",
description="Показати активний сезон і сезонні розклади"
)
async def season_command(interaction: discord.Interaction):
now = datetime.now(TZ)
state = await read_state()
mode = state.get("season_mode", "auto")
active = current_season(now, state)
mode_names = {
"auto": "Автоматично",
"summer": "Вручну: літо",
"winter": "Вручну: зима"
}
summer = state.get("summer_times", DEFAULT_SUMMER_TIMES)
winter = state.get("winter_times", DEFAULT_WINTER_TIMES)
def format_schedule(schedule):
return (
f"🌅 Ранок {schedule['morning']} | "
f"☀️ День {schedule['day']} | "
f"🌇 Вечір {schedule['evening']} | "
f"🌙 Ніч {schedule['night']}"
)
active_label = "Літо ☀️" if active == "summer" else "Зима ❄️"
await interaction.response.send_message(
f"🌦️ Сезонні налаштування\n\n"
f"Поточний сезон: {active_label}\n"
f"Режим: {mode_names.get(mode, 'Автоматично')}\n"
f"Часовий пояс: {TZ.key}\n\n"
f"Літній розклад:\n{format_schedule(summer)}\n\n"
f"Зимовий розклад:\n{format_schedule(winter)}",
ephemeral=True
)
@bot.tree.command(
name="season-set",
description="Вибрати автоматичний режим, літо або зиму"
)
@app_commands.describe(mode="Який сезон використовувати")
@app_commands.choices(mode=[
app_commands.Choice(name="Автоматично", value="auto"),
app_commands.Choice(name="Літо", value="summer"),
app_commands.Choice(name="Зима", value="winter")
])
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def season_set(
interaction: discord.Interaction,
mode: app_commands.Choice[str]
):
await update_state(timezone_mode="on", season_mode=mode.value)
await interaction.response.send_message(
f"✅ Режим сезону змінено: {mode.name}.\n"
"💾 Налаштування збережено в state.json.",
ephemeral=True
)
await update_auto_icon(force=True)
async def save_season_schedule(interaction, season, morning, day, evening, night):
values = {
"morning": morning,
"day": day,
"evening": evening,
"night": night
}
try:
schedule = validate_schedule(values)
except ValueError as error:
return await interaction.response.send_message(
f"❌ {error} Використовуй формат HH:MM, наприклад 08:30.",
ephemeral=True
)
state_key = "summer_times" if season == "summer" else "winter_times"
await update_state(timezone_mode="on", **{state_key: schedule})
season_label = "літній ☀️" if season == "summer" else "зимовий ❄️"
await interaction.response.send_message(
f"✅ {season_label.capitalize()} розклад збережено!\n\n"
f"🌅 Ранок: {morning}\n"
f"☀️ День: {day}\n"
f"🌇 Вечір: {evening}\n"
f"🌙 Ніч: {night}\n\n"
"💾 Налаштування записані в state.json.",
ephemeral=True
)
await update_auto_icon(force=True)
@bot.tree.command(
name="schedule-summer",
description="Налаштувати літній розклад іконок"
)
@app_commands.describe(
morning="Час ранку, наприклад 06:00",
day="Час дня, наприклад 12:00",
evening="Час вечора, наприклад 16:00",
night="Час ночі, наприклад 20:00"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def schedule_summer(
interaction: discord.Interaction,
morning: str,
day: str,
evening: str,
night: str
):
await save_season_schedule(interaction, "summer", morning, day, evening, night)
@bot.tree.command(
name="schedule-winter",
description="Налаштувати зимовий розклад іконок"
)
@app_commands.describe(
morning="Час ранку, наприклад 08:00",
day="Час дня, наприклад 12:00",
evening="Час вечора, наприклад 16:30",
night="Час ночі, наприклад 20:00"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def schedule_winter(
interaction: discord.Interaction,
morning: str,
day: str,
evening: str,
night: str
):
await save_season_schedule(interaction, "winter", morning, day, evening, night)

==================================================


TIME-ZONE ON


==================================================

@bot.tree.command(
name="time-zone-on",
description="Увімкнути автоматичний розклад за часовим поясом"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def time_zone_on(interaction: discord.Interaction):
await update_state(timezone_mode="on", season_mode="auto")
now = datetime.now(TZ)
mode = (
f"Літній час {utc_label(now)}"
if is_summer_time(now)
else f"Зимовий час {utc_label(now)}"
)
await interaction.response.send_message(
f"✅ Автоматичний часовий пояс увімкнено!\n\n"
f"🌍 Часовий пояс: {TZ.key}\n"
f"🕒 Режим: {mode}\n"
f"🔄 Літо/зима та відповідний розклад визначаються автоматично.",
ephemeral=True
)
await update_auto_icon(force=True)

==================================================


TIME-ZONE OFF


==================================================

@bot.tree.command(
name="time-zone-off",
description="Перейти на власний розклад зміни іконок"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def time_zone_off(interaction: discord.Interaction):
state = await read_state()
times = state.get("custom_times") or DEFAULT_CUSTOM_TIMES.copy()
await update_state(
timezone_mode="off",
custom_times=times
)
await interaction.response.send_message(
"🔧 Автоматичний розклад вимкнено.\n\n"
"Тепер працює твій власний розклад:\n\n"
f"🌅 Ранок: {times['morning']}\n"
f"☀️ День: {times['day']}\n"
f"🌇 Вечір: {times['evening']}\n"
f"🌙 Ніч: {times['night']}\n\n"
"🔄 Іконки продовжують змінюватися автоматично.\n"
"Для старого універсального розкладу використовуй /time-zone-set.\n"
"Для сезонних розкладів використовуй /schedule-summer і /schedule-winter.",
ephemeral=True
)
await update_auto_icon(force=True)

==================================================


TIME-ZONE SET


==================================================

@bot.tree.command(
name="time-zone-set",
description="Налаштувати власний розклад іконок"
)
@app_commands.describe(
morning="Час ранку, наприклад 08:00",
day="Час дня, наприклад 13:00",
evening="Час вечора, наприклад 17:00",
night="Час ночі, наприклад 22:00"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def time_zone_set(
interaction: discord.Interaction,
morning: str,
day: str,
evening: str,
night: str
):
values = {
"morning": morning,
"day": day,
"evening": evening,
"night": night
}
try:
schedule = validate_schedule(values)
except ValueError as error:
return await interaction.response.send_message(
f"❌ {error} Використовуй формат HH:MM, наприклад 08:30.",
ephemeral=True
)
await update_state(
timezone_mode="off",
custom_times=schedule
)
await interaction.response.send_message(
"✅ Власний розклад збережено!\n\n"
f"🌅 Ранок: {morning}\n"
f"☀️ День: {day}\n"
f"🌇 Вечір: {evening}\n"
f"🌙 Ніч: {night}\n\n"
"🔧 Режим: OFF\n"
f"🕒 Часовий пояс: {TZ.key}\n"
"🔄 Іконки змінюватимуться автоматично.",
ephemeral=True
)
await update_auto_icon(force=True)

==================================================


HELP


==================================================

@bot.tree.command(
name="help",
description="Список команд бота"
)
async def help_command(interaction: discord.Interaction):
await interaction.response.send_message(
"🍞 HlibCommunity AutoIcon 3.0\n\n"
"Основні команди:\n"
"/status — стан бота\n"
"/birthday — свята сьогодні\n"
"/anniversary — вік сервера\n"
"/icon-test — перевірити відсутні іконки\n"
"/icon-preview — переглянути іконку в чаті\n\n"
"Керування іконками (Manage Server):\n"
"/icon-refresh — примусово оновити іконку зараз\n"
"/icon-override — поставити тимчасову іконку на подію\n\n"
"Сезони та розклади (Manage Server):\n"
"/season — показати активний сезон і розклади\n"
"/season-set — автоматично / літо / зима\n"
"/schedule-summer — налаштувати літній розклад\n"
"/schedule-winter — налаштувати зимовий розклад\n\n"
"Керування часовим поясом (Manage Server):\n"
"/time-zone-on — автоматичне визначення сезону\n"
"/time-zone-off — старий універсальний розклад\n"
"/time-zone-set — налаштувати старий розклад\n\n"
"/help — список команд\n\n"
"🔒 Доступ мають учасники з потрібною роллю.",
ephemeral=True
)

==================================================


START


==================================================

if name == "main":
log.info("[BOOT] Запуск HlibCommunity AutoIcon 3.0")
if not TOKEN:
raise SystemExit(
"Додай DISCORD_BOT_TOKEN у змінну DISCORD_BOT_TOKEN у налаштуваннях хостингу або у файл .env"
)
try:
bot.run(TOKEN, log_handler=None)
except KeyboardInterrupt:
log.info("[STOP] Бот зупинений вручну")
except Exception:
log.exception("[FATAL] Бот аварійно завершив роботу")
raise