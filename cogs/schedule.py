"""Сезони та розклади: /season /season-set /schedule-* /time-zone-*"""

from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from core.config import TZ
from core.icon_manager import update_auto_icon
from core.icon_schedule import (
    DEFAULT_CUSTOM_TIMES,
    DEFAULT_SUMMER_TIMES,
    DEFAULT_WINTER_TIMES,
    current_season,
    is_summer_time,
    utc_label,
    validate_schedule,
)
from core.state import read_state, update_state


def format_schedule(schedule):
    return (
        f"🌅 Ранок {schedule['morning']} | "
        f"☀️ День {schedule['day']} | "
        f"🌇 Вечір {schedule['evening']} | "
        f"🌙 Ніч {schedule['night']}"
    )


class ScheduleCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ==================================================
    # SEASON
    # ==================================================

    @app_commands.command(
        name="season",
        description="Показати активний сезон і сезонні розклади"
    )
    async def season_command(self, interaction: discord.Interaction):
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

    @app_commands.command(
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
        self,
        interaction: discord.Interaction,
        mode: app_commands.Choice[str]
    ):
        await update_state(timezone_mode="on", season_mode=mode.value)

        await interaction.response.send_message(
            f"✅ Режим сезону змінено: {mode.name}.\n"
            "💾 Налаштування збережено в state.json.",
            ephemeral=True
        )

        await update_auto_icon(self.bot, force=True)

    # ==================================================
    # SEASONAL SCHEDULES
    # ==================================================

    async def _save_season_schedule(self, interaction, season, morning, day, evening, night):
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

        await update_auto_icon(self.bot, force=True)

    @app_commands.command(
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
        self,
        interaction: discord.Interaction,
        morning: str,
        day: str,
        evening: str,
        night: str
    ):
        await self._save_season_schedule(interaction, "summer", morning, day, evening, night)

    @app_commands.command(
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
        self,
        interaction: discord.Interaction,
        morning: str,
        day: str,
        evening: str,
        night: str
    ):
        await self._save_season_schedule(interaction, "winter", morning, day, evening, night)

    # ==================================================
    # TIME-ZONE ON / OFF / SET
    # ==================================================

    @app_commands.command(
        name="time-zone-on",
        description="Увімкнути автоматичний розклад за часовим поясом"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 30.0, key=None)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def time_zone_on(self, interaction: discord.Interaction):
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

        await update_auto_icon(self.bot, force=True)

    @app_commands.command(
        name="time-zone-off",
        description="Перейти на власний розклад зміни іконок"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 30.0, key=None)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def time_zone_off(self, interaction: discord.Interaction):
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

        await update_auto_icon(self.bot, force=True)

    @app_commands.command(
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
        self,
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

        await update_auto_icon(self.bot, force=True)


async def setup(bot):
    await bot.add_cog(ScheduleCog(bot))
