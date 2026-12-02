"""
Генерация кодов подписки.

Вынесено из CLI, чтобы админ-API и скрипт использовали одну и ту же логику
и одинаковые правила валидации тарифов.

Plaintext-код существует только в момент генерации: в БД пишется HMAC-хеш,
а для списков — маска. `GeneratedCode.code` — единственный способ получить
полный код, поэтому вызывающая сторона должна сразу показать/сохранить его.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SubscriptionCode
from app.subscriptions import (
    SUBSCRIPTION_PLANS,
    generate_code,
    hash_code,
    mask_code,
    plan_seconds,
)


@dataclass(frozen=True)
class GeneratedCode:
    """Пара «полный код» + сохранённая запись с хешем и маской."""

    code: str
    record: SubscriptionCode


async def generate_unique_code(db: AsyncSession) -> str:
    for _ in range(10):
        code = generate_code()
        existing = await db.execute(
            select(SubscriptionCode.id).where(
                SubscriptionCode.code == hash_code(code)
            )
        )
        if existing.scalar_one_or_none() is None:
            return code
    raise RuntimeError("Не удалось сгенерировать уникальный код")


async def create_subscription_codes(
    db: AsyncSession,
    plan: str,
    count: int,
    batch: str | None = None,
) -> list[GeneratedCode]:
    """
    Создаёт коды и добавляет их в сессию. Коммит — на вызывающей стороне,
    чтобы активация/генерация могли участвовать в общей транзакции.
    """
    if plan not in SUBSCRIPTION_PLANS:
        raise ValueError(f"Неизвестный тариф: {plan}")
    if count < 1:
        raise ValueError("Количество кодов должно быть положительным")

    seconds = plan_seconds(plan)
    created: list[GeneratedCode] = []
    for _ in range(count):
        code = await generate_unique_code(db)
        item = SubscriptionCode(
            code=hash_code(code),
            code_masked=mask_code(code),
            plan=plan,
            duration_seconds=seconds,
            batch=batch,
        )
        db.add(item)
        # Flush нужен, чтобы следующий generate_unique_code увидел этот код
        # в рамках той же транзакции.
        await db.flush()
        created.append(GeneratedCode(code=code, record=item))
    return created
