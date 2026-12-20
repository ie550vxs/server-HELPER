"""Зміна іконки сервера в Discord."""

import asyncio
import time
from datetime import datetime

import discord

from core.config import GUILD_ID, TZ, log
from core.icon_schedule import get_icon_path, resolve_active_period
from core.state import read_state, update_state

ICON_LOCK = asyncio.Lock()
_icon_retry_at = 0.0


async def get_target_guild(bot):
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        try:
            guild = await bot.fetch_guild(GUILD_ID)
        except Exception:
            log.exception("Could not find guild")
            return None
    return guild


async def apply_guild_icon_bytes(bot, icon_data: bytes):
    guild = await get_target_guild(bot)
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


async def change_server_icon(bot, period, now=None):
    now = now or datetime.now(TZ)
    icon_path = get_icon_path(now, period)

    if not icon_path.exists():
        log.error("Icon not found: %s", icon_path)
        return False

    icon_data = icon_path.read_bytes()
    if not await apply_guild_icon_bytes(bot, icon_data):
        return False

    await update_state(
        current_icon_period=period,
        current_icon_key=f"{now.year}-{now.month:02d}-{period}",
        override_until=None,
        override_label=None
    )

    log.info("Server icon changed: %s", period)
    return True


async def update_auto_icon(bot, force=False, ignore_same_key=False, cancel_override=False):
    global _icon_retry_at

    async with ICON_LOCK:
        state = await read_state()
        now = datetime.now(TZ)

        override_until_raw = state.get("override_until")

        if cancel_override:
            ignore_same_key = True
        elif override_until_raw:
            try:
                override_until = datetime.fromisoformat(override_until_raw)
                if now < override_until:
                    return False
                log.info("Temporary icon override expired, reverting to schedule")
                ignore_same_key = True
            except ValueError:
                ignore_same_key = True

        period = resolve_active_period(now, state)
        current_key = f"{now.year}-{now.month:02d}-{period}"

        if not ignore_same_key and state.get("current_icon_key") == current_key:
            return False

        if not force and time.monotonic() < _icon_retry_at:
            return False

        if not await change_server_icon(bot, period, now):
            _icon_retry_at = time.monotonic() + 600
            return False

        return True
