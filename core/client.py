"""Клас бота, перевірка доступу та фонові цикли."""

import asyncio
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from core.config import (
    ANNIVERSARY_CHECK_SECONDS,
    CHANNEL_ID,
    GUILD_ID,
    HOLIDAY_CHANNEL_ID,
    HOLIDAY_POST_HOUR,
    ICON_CHECK_SECONDS,
    SERVER_CREATED,
    SERVER_NAME,
    TZ,
    log,
)
from core.events import anniversary_message, holiday_info_for, load_holidays, years_old
from core.icon_manager import update_auto_icon
from core.state import (
    has_required_role,
    initialize_persistent_state,
    read_state,
    update_state,
)

EXTENSIONS = (
    "cogs.info",
    "cogs.icons",
    "cogs.schedule",
)

# ==================================================
# SECURITY TREE
# ==================================================


class RestrictedTree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        if interaction.guild_id != GUILD_ID:
            await interaction.response.send_message(
                f"⛔ Цей бот працює тільки на сервері {SERVER_NAME}.",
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

        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            log.exception("Could not send error message")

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
            tree_cls=RestrictedTree,
            allowed_mentions=discord.AllowedMentions.none()
        )

    async def setup_hook(self):
        log.info("[START 1/5] setup_hook запущено")

        try:
            log.info("[START 2/5] Перевіряю та оновлюю state.json і holidays.json")
            await initialize_persistent_state()
            load_holidays()
            log.info("[START 2/5] Конфігураційні файли готові")

            for extension in EXTENSIONS:
                await self.load_extension(extension)
                log.info("Loaded extension: %s", extension)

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
        log.info("Logged in as %s (%s)", self.user, self.user.id)

        for guild in list(self.guilds):
            if guild.id != GUILD_ID:
                log.warning("Leaving unauthorized guild: %s", guild.id)
                try:
                    await guild.leave()
                except Exception:
                    log.exception("Could not leave guild %s", guild.id)

    async def on_guild_join(self, guild):
        if guild.id != GUILD_ID:
            log.warning("Joined unauthorized guild %s. Leaving.", guild.id)
            try:
                await guild.leave()
            except Exception:
                log.exception("Could not leave guild %s", guild.id)

    # ==================================================
    # LOOPS
    # ==================================================

    @tasks.loop(seconds=ANNIVERSARY_CHECK_SECONDS)
    async def anniversary_loop(self):
        try:
            await self.update_anniversary()
        except Exception:
            log.exception("Anniversary update failed")

        try:
            await self.update_holiday_greeting()
        except Exception:
            log.exception("Holiday update failed")

    @anniversary_loop.before_loop
    async def before_anniversary_loop(self):
        await self.wait_until_ready()

    @tasks.loop(seconds=ICON_CHECK_SECONDS)
    async def icon_loop(self):
        try:
            await update_auto_icon(self)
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

        if state.get("anniversary_years") == years:
            return

        # Постимо лише в сам день річниці (день, коли вік змінився).
        # В інші дні просто синхронізуємо збережений вік без повідомлення.
        is_anniversary_day = years != years_old(today - timedelta(days=1))
        if not is_anniversary_day:
            await update_state(anniversary_years=years)
            return
        if "anniversary_years" not in state and not is_anniversary_day:
            await update_state(anniversary_years=years)
            return

        msg = await self.send_to_guild_channel(
            CHANNEL_ID,
            anniversary_message(years)
        )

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
