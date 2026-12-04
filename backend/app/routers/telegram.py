from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import (
    TelegramLinkOut,
    TelegramSettingsRequest,
    TelegramStatusOut,
)
from app.telegram import (
    TelegramNotConfigured,
    bot_configured,
    bot_username,
    build_deep_link,
    create_link_token,
    unlink_user,
)

router = APIRouter(prefix="/api/telegram", tags=["telegram"])


def _status(user: User) -> TelegramStatusOut:
    return TelegramStatusOut(
        configured=bot_configured(),
        linked=user.telegram_id is not None,
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        notifications_enabled=user.telegram_notifications,
    )


@router.get("/status", response_model=TelegramStatusOut)
async def get_telegram_status(current_user: User = Depends(get_current_user)):
    """Статус привязки Telegram для профиля."""
    return _status(current_user)


@router.patch("/settings", response_model=TelegramStatusOut)
async def update_telegram_settings(
    payload: TelegramSettingsRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Включает или выключает уведомления.

    Включить их без привязки нельзя: иначе пользователь ждал бы сообщений,
    которые физически некуда отправить.
    """
    if payload.notifications_enabled and current_user.telegram_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сначала привяжите Telegram",
        )
    current_user.telegram_notifications = payload.notifications_enabled
    await db.commit()
    await db.refresh(current_user)
    return _status(current_user)


@router.post("/link", response_model=TelegramLinkOut)
async def create_telegram_link(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Создаёт одноразовую ссылку привязки.

    Токен живёт `TELEGRAM_LINK_TTL_MINUTES` минут и показывается только здесь:
    в БД лежит его SHA-256. Новая ссылка гасит предыдущую.
    """
    try:
        raw_token, expires_at = await create_link_token(db, current_user)
    except TelegramNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram-бот не настроен на сервере",
        ) from exc

    return TelegramLinkOut(
        deep_link=build_deep_link(raw_token),
        token=raw_token,
        expires_at=expires_at,
        bot_username=bot_username(),
    )


@router.delete("/link", response_model=TelegramStatusOut)
async def unlink_telegram(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Отвязывает Telegram. Бот сразу перестаёт узнавать этот чат."""
    await unlink_user(db, current_user)
    return _status(current_user)
