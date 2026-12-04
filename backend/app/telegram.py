"""
Сервис привязки Telegram к аккаунту.

Сайт создаёт одноразовый токен и отдаёт deep-link `t.me/<bot>?start=<token>`.
Бот передаёт токен сюда, а сервис атомарно привязывает `telegram_id` к
пользователю. В БД хранится только SHA-256 от токена, поэтому утечка дампа
не позволяет привязать чужой Telegram к аккаунту.

Модуль не зависит от HTTP и Bot API: его используют и роутер, и polling-скрипт.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import TelegramLinkToken, User
from app.subscriptions import utcnow

# 32 байта энтропии → 43 символа url-safe. Для одноразовой ссылки с TTL
# этого с запасом достаточно.
LINK_TOKEN_BYTES = 32


class TelegramNotConfigured(Exception):
    """Бот выключен: нет токена или username."""


def bot_username() -> str:
    return settings.telegram_bot_username.strip().lstrip("@")


def bot_configured() -> bool:
    """Бот включается только при наличии и токена, и username для deep-link."""
    return bool(settings.telegram_bot_token.strip() and bot_username())


def hash_link_token(raw_token: str) -> str:
    """Необратимый SHA-256 от токена привязки."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def build_deep_link(raw_token: str) -> str:
    return f"https://t.me/{bot_username()}?start={raw_token}"


async def create_link_token(db: AsyncSession, user: User) -> tuple[str, datetime]:
    """
    Создаёт новый одноразовый токен и удаляет прежние ссылки пользователя.

    Старые токены удаляются, поэтому у пользователя всегда не больше одной
    активной ссылки: случайно отправленная в чат старая ссылка перестаёт
    работать после генерации новой.
    """
    if not bot_configured():
        raise TelegramNotConfigured()

    now = utcnow()
    # Старые использованные токены нужны недолго: только чтобы отличить
    # повторный update от чужой попытки. Через сутки их можно удалять.
    await db.execute(
        delete(TelegramLinkToken).where(
            TelegramLinkToken.created_at < now - timedelta(days=1)
        )
    )
    await db.execute(
        delete(TelegramLinkToken).where(
            TelegramLinkToken.user_id == user.id
        )
    )

    raw_token = secrets.token_urlsafe(LINK_TOKEN_BYTES)
    expires_at = now + timedelta(minutes=settings.telegram_link_ttl_minutes)
    db.add(
        TelegramLinkToken(
            token_hash=hash_link_token(raw_token),
            user_id=user.id,
            expires_at=expires_at,
        )
    )
    await db.commit()
    return raw_token, expires_at


@dataclass(frozen=True)
class LinkResult:
    """
    Результат обмена токена.

    status:
    - linked — привязка создана;
    - already_linked — этот же Telegram уже привязан к этому же пользователю
      (повторный `/start` после рестарта бота);
    - used — токен уже использован другим Telegram;
    - expired — истёк TTL;
    - not_found — токен не найден/подделан;
    - conflict — этот Telegram уже привязан к другому аккаунту.
    """

    status: str
    user: User | None = None


async def consume_link_token(
    db: AsyncSession,
    raw_token: str,
    telegram_id: int,
    telegram_username: str | None = None,
) -> LinkResult:
    """Обменивает одноразовый токен на привязку Telegram к аккаунту."""
    now = utcnow()
    token = (
        await db.execute(
            select(TelegramLinkToken)
            .where(TelegramLinkToken.token_hash == hash_link_token(raw_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        return LinkResult("not_found")

    user = (
        await db.execute(
            select(User).where(User.id == token.user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if user is None:
        return LinkResult("not_found")

    if token.used_at is not None:
        # Telegram повторяет update после рестарта бота. Если это тот же
        # аккаунт, не пугаем пользователя ошибкой «ссылка использована».
        if user.telegram_id == telegram_id:
            return LinkResult("already_linked", user)
        return LinkResult("used")

    if token.expires_at <= now:
        return LinkResult("expired")

    other = (
        await db.execute(
            select(User).where(
                User.telegram_id == telegram_id,
                User.id != user.id,
            )
        )
    ).scalar_one_or_none()
    if other is not None:
        return LinkResult("conflict")

    # Если у пользователя уже был другой Telegram, он молча заменяется:
    # старый chat_id перестаёт находить аккаунт при следующем сообщении.
    user.telegram_id = telegram_id
    user.telegram_username = telegram_username
    token.used_at = now
    try:
        await db.commit()
    except IntegrityError:
        # Гонка двух разных пользователей за один telegram_id: уникальный
        # индекс пропускает только одного. Второй получает конфликт.
        await db.rollback()
        return LinkResult("conflict")
    await db.refresh(user)
    return LinkResult("linked", user)


async def unlink_user(db: AsyncSession, user: User) -> User:
    """Отвязывает Telegram и выключает уведомления: слать их больше некуда."""
    user.telegram_id = None
    user.telegram_username = None
    user.telegram_notifications = False
    await db.commit()
    await db.refresh(user)
    return user


async def find_user_by_telegram_id(
    db: AsyncSession, telegram_id: int
) -> User | None:
    return (
        await db.execute(select(User).where(User.telegram_id == telegram_id))
    ).scalar_one_or_none()
