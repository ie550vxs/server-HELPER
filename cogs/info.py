"""Інформаційні команди: /status /birthday /anniversary /help"""

from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from core.config import SERVER_NAME, TZ, VERSION
from core.events import anniversary_message, holiday_for, years_old
from core.icon_schedule import (
    DEFAULT_CUSTOM_TIMES,
    DEFAULT_SUMMER_TIMES,
    DEFAULT_WINTER_TIMES,
    current_season,
)
from core.state import read_state

HELP_TEXT = (
    f"🍞 HlibCommunity AutoIcon v{VERSION}\n\n"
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
    "🔒 Доступ мають учасники з потрібною роллю."
)


class InfoCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="status", description="Стан бота та поточний час")
    async def status(self, interaction: discord.Interaction):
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
            f"🟢 HlibCommunity AutoIcon v{VERSION}\n\n"
            f"🍞 Сервер: {SERVER_NAME}\n"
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

    @app_commands.command(name="birthday", description="Показати свята сьогодні")
    async def birthday(self, interaction: discord.Interaction):
        today = datetime.now(TZ).date()
        holiday = holiday_for(today)

        message = f"📅 Сьогодні: {today:%d.%m.%Y}\n"

        if holiday:
            message += f"🎉 {holiday}"
        else:
            message += "Сьогодні немає свята з календаря бота."

        await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(
        name="anniversary",
        description="Показати вік сервера Хліб Community"
    )
    async def anniversary(self, interaction: discord.Interaction):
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

    @app_commands.command(name="help", description="Список команд бота")
    async def help_command(self, interaction: discord.Interaction):
        await interaction.response.send_message(HELP_TEXT, ephemeral=True)


async def setup(bot):
    await bot.add_cog(InfoCog(bot))
