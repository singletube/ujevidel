"""
Генерация кодов подписки.

Вынесено из CLI, чтобы админ-API и скрипт использовали одну и ту же логику
и одинаковые правила валидации тарифов.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SubscriptionCode
from app.subscriptions import SUBSCRIPTION_PLANS, generate_code, plan_seconds


async def generate_unique_code(db: AsyncSession) -> str:
    for _ in range(10):
        code = generate_code()
        existing = await db.execute(
            select(SubscriptionCode.id).where(SubscriptionCode.code == code)
        )
        if existing.scalar_one_or_none() is None:
            return code
    raise RuntimeError("Не удалось сгенерировать уникальный код")


async def create_subscription_codes(
    db: AsyncSession,
    plan: str,
    count: int,
    batch: str | None = None,
) -> list[SubscriptionCode]:
    """
    Создаёт коды и добавляет их в сессию. Коммит — на вызывающей стороне,
    чтобы активация/генерация могли участвовать в общей транзакции.
    """
    if plan not in SUBSCRIPTION_PLANS:
        raise ValueError(f"Неизвестный тариф: {plan}")
    if count < 1:
        raise ValueError("Количество кодов должно быть положительным")

    seconds = plan_seconds(plan)
    created: list[SubscriptionCode] = []
    for _ in range(count):
        code = await generate_unique_code(db)
        item = SubscriptionCode(
            code=code,
            plan=plan,
            duration_seconds=seconds,
            batch=batch,
        )
        db.add(item)
        created.append(item)
    await db.flush()
    return created
