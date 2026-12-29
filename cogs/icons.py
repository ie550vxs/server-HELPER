"""Команди іконок: /icon-test /icon-preview /icon-refresh /icon-override"""

import time
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

from core.config import MONTH_NAMES, MONTH_NAMES_UA, TZ, log
from core.icon_manager import ICON_LOCK, apply_guild_icon_bytes, update_auto_icon
from core.icon_schedule import (
    PERIODS,
    find_missing_icons,
    get_icon_path,
    resolve_active_period,
)
from core.state import read_state, update_state

def is_static_image(data: bytes) -> bool:
    """Перевіряє сигнатуру файлу: PNG, JPG або WEBP."""
    return (
        data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )

class IconsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._cd_until = {"refresh": 0.0, "override": 0.0}

    async def _on_cooldown(self, interaction, name) -> bool:
        left = self._cd_until[name] - time.monotonic()
        if left > 0:
            await interaction.response.send_message(
                f"⏳ Спробуй ще раз через {left:.0f} с.", ephemeral=True
            )
            return True
        return False

    @app_commands.command(
        name="icon-test",
        description="Перевірити, яких іконок не вистачає"
    )
    async def icon_test(self, interaction: discord.Interaction):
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
            missing_text = "\n".join(missing)
            embed = discord.Embed(
                title="❌ Не вистачає іконок",
                description=missing_text[:4000],
                color=discord.Color.red()
            )
            embed.set_footer(text=f"Відсутніх файлів: {len(missing)} з {total}")

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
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
        self,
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

    @app_commands.command(
        name="icon-refresh",
        description="Примусово оновити іконку сервера за поточним розкладом"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def icon_refresh(self, interaction: discord.Interaction):
        if await self._on_cooldown(interaction, "refresh"):
            return
        
        # Займаємо кулдаун до першого await, щоб паралельні виклики не пройшли.
        self._cd_until["refresh"] = time.monotonic() + 600
        await interaction.response.defer(ephemeral=True)

        now = datetime.now(TZ)
        state = await read_state()
        period = resolve_active_period(now, state)
        icon_path = get_icon_path(now, period)

        if not icon_path.is_file():
            self._cd_until["refresh"] = 0.0
            return await interaction.followup.send(
                f"❌ Не вдалося оновити: файл {icon_path.name} відсутній у папці icons/.",
                ephemeral=True
            )

        success = await update_auto_icon(
            self.bot,
            force=True,
            ignore_same_key=True,
            cancel_override=True
        )

        if success:
            await interaction.followup.send(
                f"✅ Іконку сервера примусово оновлено!\n"
                f"Файл: {icon_path.name} ({PERIODS[period]})\n"
                f"(Якщо діяла тимчасова іконка /icon-override, її скасовано.)",
                ephemeral=True
            )
        else:
            self._cd_until["refresh"] = time.monotonic() + 60
            await interaction.followup.send(
                "⚠️ Не вдалося змінити іконку. Можливо, Discord тимчасово обмежив зміну аватара сервера (рейт-ліміт) або бракує прав Manage Server.",
                ephemeral=True
            )

    @app_commands.command(
        name="icon-override",
        description="Поставити тимчасову іконку на подію (на певну кількість годин)"
    )
    @app_commands.describe(
        image="Файл зображення (PNG, JPG або WEBP)",
        hours="На скільки годин поставити (від 0.5 до 168)",
        reason="Назва події (необов'язково)"
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def icon_override(
        self,
        interaction: discord.Interaction,
        image: discord.Attachment,
        hours: app_commands.Range[float, 0.5, 168.0],
        reason: str | None = None
    ):
        if await self._on_cooldown(interaction, "override"):
            return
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

        if not is_static_image(icon_data):
            return await interaction.followup.send(
                "❌ Підтримуються лише зображення формату PNG, JPG або WEBP.",
                ephemeral=True
            )

        async with ICON_LOCK:
            if not await apply_guild_icon_bytes(self.bot, icon_data):
                return await interaction.followup.send(
                    "⚠️ Discord відхилив зміну іконки (можливий рейт-ліміт на зміну аватара або непідтримуваний файл).",
                    ephemeral=True
                )

            now = datetime.now(TZ)
            until = now + timedelta(hours=float(hours))
            label = (reason or "Подія сервера").strip()[:60] or "Подія сервера"

            await update_state(
                override_until=until.isoformat(),
                override_label=label,
                current_icon_key="override"
            )
            self._cd_until["override"] = time.monotonic() + 600

        log.info("Temporary icon override applied until %s (%r)", until.isoformat(), label)

        await interaction.followup.send(
            f"🎭 Тимчасову іконку встановлено!\n\n"
            f"📌 Подія: {label}\n"
            f"⏳ Діє до: {until:%d.%m.%Y %H:%M} ({TZ.key})\n\n"
            f"Після завершення цього часу бот автоматично поверне сезонну іконку за розкладом.\n"
            f"Для дострокового повернення використай /icon-refresh.",
            ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(IconsCog(bot))
