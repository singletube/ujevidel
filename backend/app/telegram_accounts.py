"""
Аккаунты Telegram-бота «УжеВидел».

Каждый чат получает отдельного пользователя в таблице `users`: собственные
оценки, вкус и подписка. Сайт и бот не связаны — привязка по ссылке больше
не нужна. Идентификатор — `telegram_id`, поэтому повторный `/start` или
перезапуск бота возвращает тот же аккаунт.

У бот-аккаунтов нет пароля, которым можно войти: вместо него хранится хеш
случайной строки. Username и email синтетические, но уникальные, чтобы
модель `User` оставалась общей с сайтом и не требовала отдельной таблицы.
"""

from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import hash_password
from app.models import User

BOT_AVATAR_COLOR = "#38bdf8"
BOT_EMAIL_DOMAIN = "bot.ujevidel.local"


def _display_name(
    telegram_id: int,
    username: str | None,
    first_name: str | None,
    last_name: str | None,
) -> str:
    parts = [
        part.strip()
        for part in (first_name, last_name)
        if part and part.strip()
    ]
    if parts:
        return " ".join(parts)[:120]
    if username:
        return f"@{username}"[:120]
    return f"Зритель {telegram_id}"


async def _unique_username(db: AsyncSession, telegram_id: int) -> str:
    """`tg_<id>`; суффикс нужен только при коллизии с реальной регистрацией."""
    base = f"tg_{telegram_id}"
    candidate = base
    while (
        await db.scalar(select(User.id).where(User.username == candidate))
    ) is not None:
        candidate = f"{base}_{secrets.token_hex(3)}"
    return candidate


async def _unique_email(db: AsyncSession, telegram_id: int) -> str:
    base = f"tg_{telegram_id}@{BOT_EMAIL_DOMAIN}"
    candidate = base
    while (
        await db.scalar(select(User.id).where(User.email == candidate))
    ) is not None:
        candidate = f"tg_{telegram_id}_{secrets.token_hex(3)}@{BOT_EMAIL_DOMAIN}"
    return candidate


async def get_or_create_account(
    db: AsyncSession,
    telegram_id: int,
    *,
    username: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
) -> User:
    """
    Возвращает аккаунт бота для чата, создавая его при первом обращении.

    Имя и @username синхронизируются с Telegram: пользователь мог сменить
    ник, а в боте это единственный способ показать, кто он.
    """
    display = _display_name(telegram_id, username, first_name, last_name)

    user = (
        await db.execute(select(User).where(User.telegram_id == telegram_id))
    ).scalar_one_or_none()
    if user is not None:
        changed = False
        if username and user.telegram_username != username:
            user.telegram_username = username
            changed = True
        if user.display_name != display:
            user.display_name = display
            changed = True
        if changed:
            await db.commit()
            await db.refresh(user)
        return user

    user = User(
        username=await _unique_username(db, telegram_id),
        email=await _unique_email(db, telegram_id),
        display_name=display,
        # Вход по паролю для бот-аккаунта невозможен: пароль неизвестен.
        password_hash=hash_password(secrets.token_urlsafe(32)),
        avatar_color=BOT_AVATAR_COLOR,
        telegram_id=telegram_id,
        telegram_username=username,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        # Гонка двух одновременных первых сообщений: второй процесс просто
        # перечитывает уже созданный аккаунт.
        await db.rollback()
        existing = (
            await db.execute(
                select(User).where(User.telegram_id == telegram_id)
            )
        ).scalar_one_or_none()
        if existing is None:
            raise
        return existing

    await db.refresh(user)
    return user
