"""
Активация кода подписки.

Логика общая для сайта и Telegram-бота: оба используют одни и те же коды,
тарифы и историю. Функция не коммитит транзакцию сама — вызывающий код
решает, когда фиксировать изменение вместе с ответом или сообщением.

Ошибки предметной области отделены от HTTP: роутер превращает их в 404/409,
а бот — в понятный текст в чате.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SubscriptionCode, SubscriptionEvent, User
from app.referrals import ReferralReward, reward_referral_on_activation
from app.subscriptions import (
    hash_code,
    is_active,
    mask_code,
    normalize_code,
    public_code,
    subscription_end,
    utcnow,
)


class ActivationError(ValueError):
    """Базовая ошибка активации кода."""


class CodeNotFound(ActivationError):
    """Код не найден или введён с ошибкой."""


class CodeAlreadyActivated(ActivationError):
    """Код уже был погашен другим пользователем."""


@dataclass(frozen=True)
class ActivationResult:
    """Результат успешной активации до коммита."""

    plan: str
    duration_seconds: int
    previous_until: datetime | None
    new_until: datetime
    kind: str
    reward: ReferralReward


async def activate_subscription(
    db: AsyncSession,
    user: User,
    raw_code: str,
    *,
    now: datetime | None = None,
) -> ActivationResult:
    """
    Погашает код и продлевает подписку пользователя.

    Одноразовость обеспечивается блокировкой строки кода: два параллельных
    запроса не смогут погасить один и тот же код. Продление идёт от конца
    текущей подписки, если она ещё активна.
    """
    code_hash = hash_code(raw_code)

    result = await db.execute(
        select(SubscriptionCode)
        .where(SubscriptionCode.code == code_hash)
        .with_for_update()
    )
    subscription_code = result.scalar_one_or_none()

    if subscription_code is None:
        # Совместимость с кодами, созданными до перехода на хеши. Обычно
        # init_db уже выполнил backfill, но запасной путь защищает от
        # незавершённой миграции. Найденный plaintext сразу мигрируем.
        legacy_code = normalize_code(raw_code)
        result = await db.execute(
            select(SubscriptionCode)
            .where(SubscriptionCode.code == legacy_code)
            .with_for_update()
        )
        subscription_code = result.scalar_one_or_none()
        if subscription_code is not None:
            subscription_code.code_masked = mask_code(legacy_code)
            subscription_code.code = code_hash

    if subscription_code is None:
        raise CodeNotFound()
    if subscription_code.activated_at is not None:
        raise CodeAlreadyActivated()

    # Блокируем пользователя, чтобы два разных кода не перезаписали друг друга.
    await db.execute(
        select(User.id).where(User.id == user.id).with_for_update()
    )

    moment = now or utcnow()
    previous_until = user.subscription_until
    new_until = subscription_end(
        previous_until,
        subscription_code.duration_seconds,
        now=moment,
    )
    kind = "extension" if is_active(previous_until, now=moment) else "activation"

    user.subscription_until = new_until
    subscription_code.activated_at = moment
    subscription_code.activated_by_user_id = user.id
    # Чек пишется в той же транзакции: история не расходится с состоянием.
    db.add(
        SubscriptionEvent(
            user_id=user.id,
            code_id=subscription_code.id,
            code=public_code(subscription_code.code_masked or raw_code),
            batch=subscription_code.batch,
            plan=subscription_code.plan,
            duration_seconds=subscription_code.duration_seconds,
            kind=kind,
            previous_until=previous_until,
            new_until=new_until,
        )
    )

    # Первая платная активация приглашённого запускает реферальный бонус.
    # Начисление идёт в той же транзакции, чтобы подписка и история совпадали.
    reward = await reward_referral_on_activation(db, user, now=moment)

    return ActivationResult(
        plan=subscription_code.plan,
        duration_seconds=subscription_code.duration_seconds,
        previous_until=previous_until,
        new_until=new_until,
        kind=kind,
        reward=reward,
    )
