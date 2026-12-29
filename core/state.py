"""Збереження стану бота у state.json."""

import asyncio
import json

import discord

from core.config import ROLE_ID, STATE_PATH, log
from core.icon_schedule import DEFAULT_SUMMER_TIMES, DEFAULT_WINTER_TIMES

STATE_LOCK = asyncio.Lock()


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


def has_required_role(member: discord.Member) -> bool:
    return any(role.id == ROLE_ID for role in member.roles)
