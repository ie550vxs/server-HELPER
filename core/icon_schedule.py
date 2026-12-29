"""Розклад іконок: періоди доби, сезони, шляхи до файлів (без Discord-логіки)."""

import re

from core.config import ICON_DIR, MONTH_NAMES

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

    return ICON_DIR / f"{month_num:02d}_{month_name}_{period}.png"


def find_missing_icons():
    """Повертає список лише тих іконок, яких немає."""
    missing = []

    for month_number, month_name in enumerate(MONTH_NAMES, start=1):
        for period in PERIODS:
            filename = f"{month_number:02d}_{month_name}_{period}.png"

            if not (ICON_DIR / filename).is_file():
                missing.append(filename)

    return missing
