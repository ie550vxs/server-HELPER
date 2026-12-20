"""Точка входу: python bot.py"""

from core.client import HlibBot
from core.config import TOKEN, VERSION, log

VERSION = "2.0"
bot = HlibBot()

if __name__ == "__main__":
    log.info("[BOOT] Запуск HlibCommunity AutoIcon %s", VERSION)
    
    if not TOKEN:
        raise SystemExit(
            "Додай DISCORD_BOT_TOKEN у налаштування хостингу або у файл .env"
        )

    try:
        bot.run(TOKEN, log_handler=None)
    except KeyboardInterrupt:
        log.info("[STOP] Бот зупинений вручну")
    except Exception:
        log.exception("[FATAL] Бот аварійно завершив роботу")
        raise
