"""
Настройки Telegram-бота.

Бот «УжеВидел» — отдельный продукт: не привязывается к аккаунтам сайта, а
заводит собственного пользователя на каждый чат. Здесь остаются только
общие проверки конфигурации, которые нужны и боту, и тестам.
"""

from __future__ import annotations

from app.config import settings


def bot_username() -> str:
    return settings.telegram_bot_username.strip().lstrip("@")


def bot_configured() -> bool:
    """Бот включается при наличии токена. Username нужен только для логов."""
    return bool(settings.telegram_bot_token.strip())
