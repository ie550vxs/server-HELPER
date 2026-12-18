import asyncio
import json
import logging
import os
import re

from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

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

CONFIG = json.loads(
    (ROOT / "config.json").read_text(encoding="utf-8")
)

GUILD_ID = 1536686529488093218
ROLE_ID = 1536689592776917073

CHANNEL_ID = int(CONFIG["anniversary_channel_id"])

TZ = ZoneInfo("Europe/Kyiv")

SERVER_CREATED = date(2023, 6, 29)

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
        logging.FileHandler(
            ROOT / "logs" / "bot.log",
            encoding="utf-8"
        )
    ]
)

log = logging.getLogger("HlibCommunityAutoIcon")


# ==================================================
# STATE SYSTEM
# ==================================================

async def read_state():

    async with STATE_LOCK:

        try:
            return json.loads(
                STATE_PATH.read_text(encoding="utf-8")
            )

        except (FileNotFoundError, json.JSONDecodeError):
            return {}


async def write_state(data):

    async with STATE_LOCK:

        tmp = STATE_PATH.with_suffix(".tmp")

        tmp.write_text(
            json.dumps(
                data,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        tmp.replace(STATE_PATH)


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

# Summer: UTC+3
SUMMER_TIMES = {
    "morning": "06:00",
    "day": "12:00",
    "evening": "16:00",
    "night": "20:00"
}

# Winter: UTC+2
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
# CHANGE SERVER ICON
# ==================================================

async def change_server_icon(period):

    guild = bot.get_guild(GUILD_ID)

    if guild is None:

        try:
            guild = await bot.fetch_guild(GUILD_ID)

        except Exception:
            log.exception("Could not find guild")
            return False

    now = datetime.now(TZ)

    icon_path = get_icon_path(now, period)

    if not icon_path.exists():

        log.error(
            "Icon not found: %s",
            icon_path
        )

        return False

    try:

        icon_data = icon_path.read_bytes()

        await guild.edit(icon=icon_data)

        state = await read_state()

        state["current_icon_period"] = period
        state["current_icon_key"] = (
            f"{now.year}-{now.month:02d}-{period}"
        )

        await write_state(state)

        log.info(
            "Server icon changed: %s",
            period
        )

        return True

    except discord.Forbidden:

        log.error(
            "Bot does not have Manage Server permission"
        )

        return False

    except Exception:

        log.exception("Could not change server icon")

        return False


# ==================================================
# AUTOMATIC ICON UPDATE
# ==================================================

async def update_auto_icon():

    state = await read_state()

    mode = state.get("timezone_mode", "on")

    now = datetime.now(TZ)

    if mode == "on":

        period = get_icon_period(now)

    else:

        custom_times = state.get(
            "custom_times",
            DEFAULT_CUSTOM_TIMES
        )

        period = get_period_from_schedule(
            now,
            custom_times
        )

    current_key = (
        f"{now.year}-{now.month:02d}-{period}"
    )

    if state.get("current_icon_key") == current_key:
        return

    await change_server_icon(period)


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
        f"Дата створення: **29.06.2023**\n\n"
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

            await guild.leave()

    # ==================================================
    # ANNIVERSARY LOOP
    # ==================================================

    @tasks.loop(
        seconds=int(CONFIG.get(
            "anniversary_check_seconds",
            3600
        ))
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

    @tasks.loop(minutes=1)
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

        state.update(
            anniversary_years=years,
            anniversary_message_id=msg.id
        )

        await write_state(state)


# ==================================================
# CREATE BOT
# ==================================================

bot = HlibBot()


# ==================================================
# STATUS
# ==================================================

@bot.tree.command(
    name="status",
    description="Стан бота та час у Києві"
)
async def status(interaction: discord.Interaction):

    now = datetime.now(TZ)

    state = await read_state()

    mode = state.get("timezone_mode", "on")

    mode_text = (
        "Автоматичний Kyiv"
        if mode == "on"
        else "Власний розклад"
    )

    summer_text = (
        "Літній UTC+3"
        if is_summer_time(now)
        else "Зимовий UTC+2"
    )

    await interaction.response.send_message(
        f"🟢 **HlibCommunity AutoIcon 2.0**\n\n"
        f"🍞 Сервер: Хліб Community\n"
        f"🕒 Київ: {now:%d.%m.%Y %H:%M:%S}\n"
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

    if years < 0:

        return await interaction.response.send_message(
            "Дата створення сервера ще не настала.",
            ephemeral=True
        )

    await interaction.response.send_message(
        anniversary_message(years),
        ephemeral=True
    )


# ==================================================
# TIME-ZONE ON
# ==================================================

@bot.tree.command(
    name="time-zone-on",
    description="Увімкнути автоматичний час Києва"
)
async def time_zone_on(interaction: discord.Interaction):

    state = await read_state()

    state["timezone_mode"] = "on"

    await write_state(state)

    now = datetime.now(TZ)

    mode = (
        "Літній час UTC+3"
        if is_summer_time(now)
        else "Зимовий час UTC+2"
    )

    await interaction.response.send_message(
        f"✅ **Time zone Kyiv увімкнено!**\n\n"
        f"🌍 Часовий пояс: `Europe/Kyiv`\n"
        f"🕒 Режим: **{mode}**\n"
        f"🔄 Літній та зимовий час визначаються автоматично.",
        ephemeral=True
    )

    await update_auto_icon()


# ==================================================
# TIME-ZONE OFF
# ==================================================

@bot.tree.command(
    name="time-zone-off",
    description="Перейти на власний розклад зміни іконок"
)
async def time_zone_off(interaction: discord.Interaction):

    state = await read_state()

    state["timezone_mode"] = "off"

    if "custom_times" not in state:
        state["custom_times"] = DEFAULT_CUSTOM_TIMES.copy()

    await write_state(state)

    times = state["custom_times"]

    await interaction.response.send_message(
        "🔧 **Київський автоматичний розклад вимкнено.**\n\n"
        "Тепер працює твій власний розклад:\n\n"
        f"🌅 Ранок: `{times['morning']}`\n"
        f"☀️ День: `{times['day']}`\n"
        f"🌇 Вечір: `{times['evening']}`\n"
        f"🌙 Ніч: `{times['night']}`\n\n"
        "🔄 Іконки продовжують змінюватися автоматично.\n"
        "Для налаштування часу використовуй `/time-zone-set`.",
        ephemeral=True
    )

    await update_auto_icon()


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

            if not re.fullmatch(r"\d{2}:\d{2}", value):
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

    state = await read_state()

    state["timezone_mode"] = "off"
    state["custom_times"] = values

    await write_state(state)

    await interaction.response.send_message(
        "✅ **Власний розклад збережено!**\n\n"
        f"🌅 Ранок: `{morning}`\n"
        f"☀️ День: `{day}`\n"
        f"🌇 Вечір: `{evening}`\n"
        f"🌙 Ніч: `{night}`\n\n"
        "🔧 Режим: OFF\n"
        "🕒 Часовий пояс: Europe/Kyiv\n"
        "🔄 Іконки змінюватимуться автоматично.",
        ephemeral=True
    )

    await update_auto_icon()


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
        "`/time-zone-on` — автоматичний час Києва\n"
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

    bot.run(TOKEN)
