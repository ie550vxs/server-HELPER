"""Свята, Великдень та ювілей сервера."""

import json
from datetime import date, timedelta

from core.config import CREATOR_BIRTHDAY, HOLIDAYS_PATH, SERVER_CREATED, SERVER_NAME, log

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

def _fill(text):
    """Підставляє назву сервера замість {server}."""
    return text.replace("{server}", SERVER_NAME) if text else text

def holiday_info_for(today):
    """Повертає (ключ_свята, назва_для_команди, текст_привітання_в_канал)."""
    if (today.month, today.day) == (SERVER_CREATED.month, SERVER_CREATED.day):
        return (
            "server_birthday",
            "🍞 День народження Хліб Community",
            None
        )

    holidays = load_holidays()

    if CREATOR_BIRTHDAY and (today.month, today.day) == CREATOR_BIRTHDAY:
        entry = holidays.get("creator_birthday")
        if entry:
            return ("creator_birthday", entry["title"], _fill(entry.get("greeting")))
            
    if today == easter_sunday(today.year):
        entry = holidays.get("easter")
        if entry:
            return ("easter", entry["title"], _fill(entry.get("greeting")))
            
    date_key = f"{today.month:02d}-{today.day:02d}"
    entry = holidays.get(date_key)
    if entry:
        return (date_key, entry["title"], _fill(entry.get("greeting")))
        
    return None


def holiday_for(today):
    info = holiday_info_for(today)
    return info[1] if info else None

# ==================================================
# ANNIVERSARY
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
        f"🍞 Хліб Community\n\n"
        f"🎉 Нашому серверу вже {years} {year_word(years)}!\n\n"
        f"Дата створення: {SERVER_CREATED:%d.%m.%Y}\n\n"
        f"Дякуємо, що ви з нами!"
    )
