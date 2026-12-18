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

(ROOT / "logs").mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT / ".env", override=True)

TOKEN = os.getenv("DISCORD_BOT_TOKEN")

CONFIG_PATH = ROOT / "config.json"

if not CONFIG_PATH.exists():
    raise SystemExit(
        "Немає config.json. Скопіюй config.json.example у config.json"
    )

CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

GUILD_ID = int(CONFIG["guild_id"])
ROLE_ID = int(CONFIG["role_id"])

CHANNEL_ID = int(CONFIG["anniversary_channel_id"])

try:
    TZ = ZoneInfo(CONFIG.get("timezone", "Europe/Kyiv"))
except Exception:
    raise SystemExit(
        f"Невірний часовий пояс у config.json: {CONFIG.get('timezone')!r}"
    )

SERVER_CREATED = date.fromisoformat(CONFIG["server_created"])

try:
    _bm, _bd = map(int, CONFIG["user_birthday"].split("-"))
    date(2000, _bm, _bd)
    CREATOR_BIRTHDAY = (_bm, _bd)
except (KeyError, ValueError):
    CREATOR_BIRTHDAY = None

STATE_PATH = ROOT / "state.json"
STATE_LOCK = asyncio.Lock()

ICON_DIR = ROOT / "icons"

MONTH_NAMES = [
    "January", "February", "March",
    "April", "May", "June",
    "July", "August", "September",
    "October", "November", "December"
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
            json.dumps(state, ensure_ascii=False, indent=2),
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

# Summer (DST active)
SUMMER_TIMES = {
    "morning": "06:00",
    "day": "12:00",
    "evening": "16:00",
    "night": "20:00"
}

# Winter (DST inactive)
WINTER_TIMES = {
    "morning": "08:00",
    "day": "12:00",
    "evening": "16:30",
    "night": "20:00"
}

# Default custom schedule
DEFAULT_CUSTOM_TIMES = {
    "morning": "08:00",
    "day": "12:00",
    "evening": "17:00",
    "night": "22:00"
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

    # Before the first scheduled time, use the last period.
    result = ordered[-1][0]

    for period, minutes in ordered:
        if current_minutes >= minutes:
            result = period

    return result


def get_icon_period(now):
    schedule = (
        SUMMER_TIMES
        if is_summer_time(now)
        else WINTER_TIMES
    )

    return get_period_from_schedule(now, schedule)


def get_icon_path(now, period):
    month_name = MONTH_NAMES[now.month - 1]

    return (
        ICON_DIR
        / f"{now.month:02d}_{month_name}_{period}.png"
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

async def change_server_icon(period, now=None):

    guild = bot.get_guild(GUILD_ID)

    if guild is None:
        try:
            guild = await bot.fetch_guild(GUILD_ID)
        except Exception:
            log.exception("Could not find guild")
            return False

    now = now or datetime.now(TZ)
    icon_path = get_icon_path(now, period)

    if not icon_path.exists():
        log.error("Icon not found: %s", icon_path)
        return False

    try:
        icon_data = icon_path.read_bytes()

        await guild.edit(icon=icon_data)

        await update_state(
            current_icon_period=period,
            current_icon_key=f"{now.year}-{now.month:02d}-{period}"
        )

        log.info("Server icon changed: %s", period)
        return True

    except discord.Forbidden:
        log.error("Bot does not have Manage Server permission")
        return False

    except Exception:
        log.exception("Could not change server icon")
        return False


# ==================================================
# AUTOMATIC ICON UPDATE
# ==================================================

ICON_LOCK = asyncio.Lock()
_icon_retry_at = 0.0


async def update_auto_icon(force=False):
    global _icon_retry_at

    async with ICON_LOCK:
        state = await read_state()
        now = datetime.now(TZ)

        if state.get("timezone_mode", "on") == "on":
            period = get_icon_period(now)
        else:
            period = get_period_from_schedule(
                now,
                state.get("custom_times", DEFAULT_CUSTOM_TIMES)
            )

        current_key = f"{now.year}-{now.month:02d}-{period}"

        if state.get("current_icon_key") == current_key:
            return

        if not force and time.monotonic() < _icon_retry_at:
            return

        if not await change_server_icon(period, now):
            _icon_retry_at = time.monotonic() + 600  # Retry in 10 min.


# ==================================================
# ORTHODOX EASTER
# ==================================================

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


# ==================================================
# HOLIDAYS
# ==================================================

def holiday_for(today):

    if today == date(today.year, 6, 29):
        return "🍞 День народження Хліб Community"

    if CREATOR_BIRTHDAY and (today.month, today.day) == CREATOR_BIRTHDAY:
        return "🎂 День народження засновника сервера"

    if (today.month, today.day) == (10, 31):
        return "🎃 Halloween"

    if (today.month, today.day) == (12, 25):
        return "🎄 Різдво"

    if (today.month, today.day) in ((12, 31), (1, 1)):
        return "✨ Новий рік"

    if today == easter_sunday(today.year):
        return "🐣 Великдень"

    return None


# ==================================================
# ANNIVERSARY SYSTEM
# ==================================================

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
        f"🍞 **Хліб Community**\n\n"
        f"🎉 Нашому серверу вже **{years} {year_word(years)}**!\n\n"
        f"Дата створення: **{SERVER_CREATED:%d.%m.%Y}**\n\n"
        f"Дякуємо, що ви з нами!"
    )


# ==================================================
# SECURITY TREE
# ==================================================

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


# ==================================================
# BOT
# ==================================================

class HlibBot(commands.Bot):

    def __init__(self):

        intents = discord.Intents.none()
        intents.guilds = True

        super().__init__(
            command_prefix="!",
            intents=intents,
            tree_cls=RestrictedTree
        )

    async def setup_hook(self):

        guild = discord.Object(id=GUILD_ID)

        self.tree.copy_global_to(guild=guild)

        synced = await self.tree.sync(guild=guild)

        log.info(
            "Synced %s commands to guild %s",
            len(synced),
            GUILD_ID
        )

        self.anniversary_loop.start()
        self.icon_loop.start()

    async def on_ready(self):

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
    # ANNIVERSARY LOOP
    # ==================================================

    @tasks.loop(
        seconds=int(CONFIG.get("anniversary_check_seconds", 3600))
    )
    async def anniversary_loop(self):

        try:
            await self.update_anniversary()
        except Exception:
            log.exception("Anniversary update failed")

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
    # ANNIVERSARY MESSAGE
    # ==================================================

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

        channel = self.get_channel(CHANNEL_ID)

        if channel is None:
            channel = await self.fetch_channel(CHANNEL_ID)

        if not hasattr(channel, "guild"):
            raise RuntimeError(
                "Anniversary channel is not a guild channel"
            )

        if channel.guild.id != GUILD_ID:
            raise RuntimeError(
                "Anniversary channel belongs to another server"
            )

        content = anniversary_message(years)
        msg = None

        if state.get("anniversary_message_id"):
            try:
                msg = await channel.fetch_message(
                    int(state["anniversary_message_id"])
                )
            except discord.NotFound:
                msg = None

        if msg:
            await msg.edit(content=content)
        else:
            msg = await channel.send(content)

        await update_state(
            anniversary_years=years,
            anniversary_message_id=msg.id
        )


# ==================================================
# CREATE BOT
# ==================================================

bot = HlibBot()


# ==================================================
# STATUS
# ==================================================

@bot.tree.command(
    name="status",
    description="Стан бота та поточний час"
)
async def status(interaction: discord.Interaction):

    now = datetime.now(TZ)
    state = await read_state()

    mode = state.get("timezone_mode", "on")

    mode_text = (
        "Автоматичний (за часовим поясом)"
        if mode == "on"
        else "Власний розклад"
    )

    summer_text = (
        f"Літній {utc_label(now)}"
        if is_summer_time(now)
        else f"Зимовий {utc_label(now)}"
    )

    await interaction.response.send_message(
        f"🟢 **HlibCommunity AutoIcon 2.0**\n\n"
        f"🍞 Сервер: Хліб Community\n"
        f"🕒 {TZ.key}: {now:%d.%m.%Y %H:%M:%S}\n"
        f"🌍 Режим: **{mode_text}**\n"
        f"☀️ Сезонний час: **{summer_text}**\n"
        f"🔒 Перевірка ролі: активна\n"
        f"📡 Статус: працює",
        ephemeral=True
    )


# ==================================================
# BIRTHDAY / HOLIDAYS
# ==================================================

@bot.tree.command(
    name="birthday",
    description="Показати свята сьогодні"
)
async def birthday(interaction: discord.Interaction):

    today = datetime.now(TZ).date()
    holiday = holiday_for(today)

    message = f"📅 Сьогодні: **{today:%d.%m.%Y}**\n"

    if holiday:
        message += f"🎉 {holiday}"
    else:
        message += "Сьогодні немає свята з календаря бота."

    await interaction.response.send_message(
        message,
        ephemeral=True
    )


# ==================================================
# ANNIVERSARY COMMAND
# ==================================================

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


# ==================================================
# ICON TEST COMMAND
# ==================================================

@bot.tree.command(
    name="icon-test",
    description="Перевірити, яких іконок не вистачає"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def icon_test(interaction: discord.Interaction):

    missing = find_missing_icons()

    if not missing:
        embed = discord.Embed(
            title="✅ Перевірка іконок завершена",
            description=(
                "Усі **48 іконок** знайдено!\n"
                "Відсутніх файлів немає."
            ),
            color=discord.Color.green()
        )
    else:
        missing_text = "\n".join(
            f"`{filename}`"
            for filename in missing
        )

        embed = discord.Embed(
            title="❌ Не вистачає іконок",
            description=missing_text,
            color=discord.Color.red()
        )

        embed.set_footer(
            text=f"Відсутніх файлів: {len(missing)} з 48"
        )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


# ==================================================
# TIME-ZONE ON
# ==================================================

@bot.tree.command(
    name="time-zone-on",
    description="Увімкнути автоматичний розклад за часовим поясом"
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.checks.cooldown(1, 30.0, key=None)
@app_commands.checks.has_permissions(manage_guild=True)
async def time_zone_on(interaction: discord.Interaction):

    await update_state(timezone_mode="on")

    now = datetime.now(TZ)

    mode = (
        f"Літній час {utc_label(now)}"
        if is_summer_time(now)
        else f"Зимовий час {utc_label(now)}"
    )

    await interaction.response.send_message(
        f"✅ **Автоматичний часовий пояс увімкнено!**\n\n"
        f"🌍 Часовий пояс: `{TZ.key}`\n"
        f"🕒 Режим: **{mode}**\n"
        f"🔄 Літній та зимовий час визначаються автоматично.",
        ephemeral=True
    )

    await update_auto_icon(force=True)


# ==================================================
# TIME-ZONE OFF
# ==================================================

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
        "🔧 **Автоматичний розклад вимкнено.**\n\n"
        "Тепер працює твій власний розклад:\n\n"
        f"🌅 Ранок: `{times['morning']}`\n"
        f"☀️ День: `{times['day']}`\n"
        f"🌇 Вечір: `{times['evening']}`\n"
        f"🌙 Ніч: `{times['night']}`\n\n"
        "🔄 Іконки продовжують змінюватися автоматично.\n"
        "Для налаштування часу використовуй `/time-zone-set`.",
        ephemeral=True
    )

    await update_auto_icon(force=True)


# ==================================================
# TIME-ZONE SET
# ==================================================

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

    parsed = {}

    try:
        for period, value in values.items():

            if not re.fullmatch(r"\d{2}:\d{2}", value, re.ASCII):
                raise ValueError

            hour, minute = map(int, value.split(":"))

            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError

            parsed[period] = hour * 60 + minute

    except (ValueError, TypeError):
        return await interaction.response.send_message(
            "❌ Неправильний формат часу.\n"
            "Використовуй формат `HH:MM`, наприклад `08:30`.",
            ephemeral=True
        )

    if len(set(parsed.values())) != 4:
        return await interaction.response.send_message(
            "❌ Час кожної частини доби має бути різним.",
            ephemeral=True
        )

    await update_state(
        timezone_mode="off",
        custom_times=values
    )

    await interaction.response.send_message(
        "✅ **Власний розклад збережено!**\n\n"
        f"🌅 Ранок: `{morning}`\n"
        f"☀️ День: `{day}`\n"
        f"🌇 Вечір: `{evening}`\n"
        f"🌙 Ніч: `{night}`\n\n"
        "🔧 Режим: OFF\n"
        f"🕒 Часовий пояс: {TZ.key}\n"
        "🔄 Іконки змінюватимуться автоматично.",
        ephemeral=True
    )

    await update_auto_icon(force=True)


# ==================================================
# HELP
# ==================================================

@bot.tree.command(
    name="help",
    description="Список команд бота"
)
async def help_command(interaction: discord.Interaction):

    await interaction.response.send_message(
        "**🍞 HlibCommunity AutoIcon 2.0**\n\n"
        "**Основні команди:**\n"
        "`/status` — стан бота\n"
        "`/birthday` — свята сьогодні\n"
        "`/anniversary` — вік сервера\n\n"
        "**Керування іконками:**\n"
        "`/icon-test` — перевірити відсутні іконки\n"
        "`/time-zone-on` — автоматичний розклад за часовим поясом\n"
        "`/time-zone-off` — власний розклад\n"
        "`/time-zone-set` — налаштувати години\n\n"
        "`/help` — список команд\n\n"
        "🔒 Доступ мають учасники з потрібною роллю.",
        ephemeral=True
    )


# ==================================================
# START
# ==================================================

if __name__ == "__main__":

    if not TOKEN:
        raise SystemExit(
            "Додай DISCORD_BOT_TOKEN у файл .env"
        )

    bot.run(TOKEN, log_handler=None)
