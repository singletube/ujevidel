"""
DB-backed rate limit для чувствительных операций.

Счётчики хранятся в PostgreSQL, поэтому лимит общий для всех воркеров,
переживает перезапуск и не обнуляется деплоем. Это принципиально для защиты
от перебора кодов подписки и пароля админ-панели.

Попытки коммитятся до проверки кода/секрета: иначе неудачная попытка
откатилась бы вместе с ошибкой и перебор был бы бесплатным.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SubscriptionAttempt
from app.subscriptions import utcnow


@dataclass(frozen=True)
class AttemptLimit:
    """Одно правило: сколько попыток за окно для конкретного ключа."""

    scope: str
    key: str
    limit: int
    window_seconds: int


async def enforce_attempt_limits(
    db: AsyncSession,
    limits: list[AttemptLimit],
) -> None:
    """
    Регистрирует попытки и бросает `429`, если лимит превышен.

    Лимит считается включительно: при `limit=3` первые три попытки проходят,
    четвёртая получает `429` и `Retry-After`. Все проверяемые попытки
    записываются в БД и коммитятся, даже если одна из них уже превысила
    лимит — иначе атакующий мог бы бесплатно продолжать перебор.
    """
    active = [item for item in limits if item.limit > 0]
    if not active:
        return

    now = utcnow()
    retry_after = 0

    # Глобальная уборка: не даём таблице расти от одноразовых IP/ключей,
    # которые больше никогда не встретятся. Неделя с запасом покрывает
    # любое разумное окно лимита.
    max_window = max(item.window_seconds for item in active)
    global_retention = max(max_window, 7 * 24 * 3600)
    await db.execute(
        delete(SubscriptionAttempt).where(
            SubscriptionAttempt.created_at
            < now - timedelta(seconds=global_retention)
        )
    )

    for item in active:
        cutoff = now - timedelta(seconds=item.window_seconds)
        await db.execute(
            delete(SubscriptionAttempt).where(
                SubscriptionAttempt.scope == item.scope,
                SubscriptionAttempt.key == item.key,
                SubscriptionAttempt.created_at < cutoff,
            )
        )
        db.add(
            SubscriptionAttempt(
                scope=item.scope,
                key=item.key,
                created_at=now,
            )
        )

    await db.flush()

    for item in active:
        cutoff = now - timedelta(seconds=item.window_seconds)
        count = await db.scalar(
            select(func.count())
            .select_from(SubscriptionAttempt)
            .where(
                SubscriptionAttempt.scope == item.scope,
                SubscriptionAttempt.key == item.key,
                SubscriptionAttempt.created_at >= cutoff,
            )
        )
        if int(count or 0) <= item.limit:
            continue

        oldest = await db.scalar(
            select(func.min(SubscriptionAttempt.created_at)).where(
                SubscriptionAttempt.scope == item.scope,
                SubscriptionAttempt.key == item.key,
                SubscriptionAttempt.created_at >= cutoff,
            )
        )
        if oldest is not None:
            wait = int(
                (oldest + timedelta(seconds=item.window_seconds) - now).total_seconds()
            ) + 1
            retry_after = max(retry_after, max(1, wait))

    await db.commit()

    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много попыток. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )
