"""
Реферальная программа.

Пользователь делится личным кодом `REF-XXXXXXXX` или ссылкой `/?ref=CODE`.
Приглашённый может привязать код при регистрации или вручную до первой
платной активации. Когда он впервые активирует код подписки, бонусные дни
получают оба участника.

Ключевые ограничения:
- одна запись `Referral` на приглашённого;
- самореферал запрещён;
- бонус начисляется только за первую платную активацию;
- у приглашающего есть настраиваемый лимит наград.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Referral, SubscriptionEvent, User
from app.subscriptions import CODE_ALPHABET, DAY, subscription_end, utcnow

REFERRAL_PREFIX = "REF"
REFERRAL_BODY_LEN = 8
REFERRAL_PLAN = "referral"
REFERRAL_BATCH = "referral"
REFERRAL_PENDING = "pending"
REFERRAL_REWARDED = "rewarded"
REFERRAL_REJECTED = "rejected"


class ReferralError(ValueError):
    """Базовая ошибка реферальной привязки."""


class ReferralNotFound(ReferralError):
    pass


class ReferralSelf(ReferralError):
    pass


class ReferralAlreadyLinked(ReferralError):
    pass


class ReferralTooLate(ReferralError):
    pass


@dataclass
class ReferralReward:
    referred_seconds: int = 0
    referrer_seconds: int = 0
    referrer_id: int | None = None
    referral_id: int | None = None

    @property
    def referred_days(self) -> int:
        return self.referred_seconds // DAY

    @property
    def referrer_days(self) -> int:
        return self.referrer_seconds // DAY


def bonus_seconds() -> int:
    return max(0, settings.referral_bonus_days) * DAY


def generate_referral_code() -> str:
    body = "".join(
        secrets.choice(CODE_ALPHABET) for _ in range(REFERRAL_BODY_LEN)
    )
    return f"{REFERRAL_PREFIX}-{body}"


def normalize_referral_code(raw: str | None) -> str:
    """
    Приводит код к виду `REF-XXXXXXXX`.

    Прощает строчные буквы, пробелы, дефисы и отсутствие префикса:
    `ref abcd efgh`, `ABCDEFGH` и `REF-ABCD-EFGH` дают один код.
    """
    text = "".join(ch for ch in (raw or "").upper() if ch.isalnum())
    body_len = REFERRAL_BODY_LEN
    prefix_len = len(REFERRAL_PREFIX)
    if text.startswith(REFERRAL_PREFIX) and len(text) == prefix_len + body_len:
        return f"{REFERRAL_PREFIX}-{text[prefix_len:]}"
    if len(text) == body_len:
        return f"{REFERRAL_PREFIX}-{text}"
    return (raw or "").strip().upper()


async def ensure_referral_code(db: AsyncSession, user: User) -> str:
    """Возвращает личный код, лениво создавая его для старых/гостевых аккаунтов."""
    if user.referral_code:
        return user.referral_code

    for _ in range(20):
        code = generate_referral_code()
        exists = (
            await db.execute(select(User.id).where(User.referral_code == code))
        ).scalar_one_or_none()
        if exists is None:
            user.referral_code = code
            await db.flush()
            return code
    raise ReferralError("Не удалось сгенерировать реферальный код")


async def find_user_by_referral_code(
    db: AsyncSession, raw: str | None
) -> User | None:
    code = normalize_referral_code(raw)
    if not code:
        return None
    result = await db.execute(select(User).where(User.referral_code == code))
    return result.scalar_one_or_none()


async def link_referral(
    db: AsyncSession,
    referrer: User,
    referred: User,
    source: str = "registration",
) -> Referral:
    if referrer.id == referred.id:
        raise ReferralSelf("Нельзя использовать свой реферальный код")

    existing = (
        await db.execute(
            select(Referral).where(Referral.referred_user_id == referred.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ReferralAlreadyLinked("К аккаунту уже привязан реферальный код")

    referral = Referral(
        referrer_user_id=referrer.id,
        referred_user_id=referred.id,
        code=referrer.referral_code or "",
        source=source,
        status=REFERRAL_PENDING,
    )
    db.add(referral)
    await db.flush()
    return referral


async def _has_paid_activation(db: AsyncSession, user_id: int) -> bool:
    result = await db.execute(
        select(SubscriptionEvent.id)
        .where(
            SubscriptionEvent.user_id == user_id,
            SubscriptionEvent.kind.in_(("activation", "extension")),
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def apply_referral(
    db: AsyncSession, user: User, raw_code: str
) -> Referral:
    referrer = await find_user_by_referral_code(db, raw_code)
    if referrer is None:
        raise ReferralNotFound("Реферальный код не найден")
    if referrer.id == user.id:
        raise ReferralSelf("Нельзя использовать свой реферальный код")

    existing = (
        await db.execute(
            select(Referral).where(Referral.referred_user_id == user.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ReferralAlreadyLinked("К аккаунту уже привязан реферальный код")

    if user.subscription_active or await _has_paid_activation(db, user.id):
        raise ReferralTooLate(
            "Реферальный код можно применить только до первой активации подписки"
        )

    return await link_referral(db, referrer, user, source="apply")


async def reward_referral_on_activation(
    db: AsyncSession,
    user: User,
    now: datetime | None = None,
) -> ReferralReward:
    """
    Начисляет бонус за первую платную активацию приглашённого.

    Вызывается из активации кода в той же транзакции. Повторные активации
    ничего не делают: `rewarded_at` выставляется один раз.
    """
    moment = now or utcnow()
    result = await db.execute(
        select(Referral)
        .where(
            Referral.referred_user_id == user.id,
            Referral.status == REFERRAL_PENDING,
            Referral.rewarded_at.is_(None),
        )
        .with_for_update()
    )
    referral = result.scalar_one_or_none()
    if referral is None:
        return ReferralReward()

    if referral.referrer_user_id == user.id:
        referral.status = REFERRAL_REJECTED
        referral.rewarded_at = moment
        return ReferralReward()

    referrer = (
        await db.execute(
            select(User)
            .where(User.id == referral.referrer_user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if referrer is None:
        referral.status = REFERRAL_REJECTED
        referral.rewarded_at = moment
        return ReferralReward()

    base_bonus = bonus_seconds()
    referrer_bonus = base_bonus
    max_rewards = max(0, settings.referral_max_rewards)
    if base_bonus > 0 and max_rewards > 0:
        rewarded_count = (
            await db.execute(
                select(func.count(Referral.id)).where(
                    Referral.referrer_user_id == referrer.id,
                    Referral.rewarded_at.is_not(None),
                    Referral.id != referral.id,
                )
            )
        ).scalar_one()
        if int(rewarded_count) >= max_rewards:
            referrer_bonus = 0

    referred_bonus = base_bonus

    if referred_bonus > 0:
        previous_until = user.subscription_until
        new_until = subscription_end(previous_until, referred_bonus, now=moment)
        user.subscription_until = new_until
        db.add(
            SubscriptionEvent(
                user_id=user.id,
                code_id=None,
                code=None,
                batch=REFERRAL_BATCH,
                plan=REFERRAL_PLAN,
                duration_seconds=referred_bonus,
                kind="referral_bonus",
                previous_until=previous_until,
                new_until=new_until,
            )
        )

    if referrer_bonus > 0:
        previous_until = referrer.subscription_until
        new_until = subscription_end(previous_until, referrer_bonus, now=moment)
        referrer.subscription_until = new_until
        db.add(
            SubscriptionEvent(
                user_id=referrer.id,
                code_id=None,
                code=None,
                batch=REFERRAL_BATCH,
                plan=REFERRAL_PLAN,
                duration_seconds=referrer_bonus,
                kind="referral_bonus",
                previous_until=previous_until,
                new_until=new_until,
            )
        )

    referral.status = REFERRAL_REWARDED
    referral.rewarded_at = moment
    referral.referrer_reward_seconds = referrer_bonus
    referral.referred_reward_seconds = referred_bonus

    return ReferralReward(
        referred_seconds=referred_bonus,
        referrer_seconds=referrer_bonus,
        referrer_id=referrer.id,
        referral_id=referral.id,
    )


async def get_referral_info(db: AsyncSession, user: User) -> dict:
    """Сводка для профиля: личный код, статистика и приглашённые."""
    code = await ensure_referral_code(db, user)
    base_bonus = bonus_seconds()
    max_rewards = max(0, settings.referral_max_rewards)

    invited_count = (
        await db.execute(
            select(func.count(Referral.id)).where(
                Referral.referrer_user_id == user.id
            )
        )
    ).scalar_one()
    rewarded_count = (
        await db.execute(
            select(func.count(Referral.id)).where(
                Referral.referrer_user_id == user.id,
                Referral.rewarded_at.is_not(None),
            )
        )
    ).scalar_one()
    bonus_seconds_earned = (
        await db.execute(
            select(func.coalesce(func.sum(Referral.referrer_reward_seconds), 0)).where(
                Referral.referrer_user_id == user.id
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            select(Referral, User)
            .join(User, User.id == Referral.referred_user_id)
            .where(Referral.referrer_user_id == user.id)
            .order_by(Referral.created_at.desc(), Referral.id.desc())
            .limit(20)
        )
    ).all()

    referrals = []
    for item, referred in rows:
        referrals.append(
            {
                "id": item.id,
                "display_name": referred.display_name,
                "username": referred.username,
                "status": item.status,
                "source": item.source,
                "bonus_days": item.referrer_reward_seconds // DAY,
                "referrer_reward_seconds": item.referrer_reward_seconds,
                "referred_reward_seconds": item.referred_reward_seconds,
                "capped": (
                    item.rewarded_at is not None
                    and base_bonus > 0
                    and item.referrer_reward_seconds == 0
                ),
                "created_at": item.created_at,
                "rewarded_at": item.rewarded_at,
            }
        )

    applied_row = (
        await db.execute(
            select(Referral, User)
            .join(User, User.id == Referral.referrer_user_id)
            .where(Referral.referred_user_id == user.id)
            .limit(1)
        )
    ).first()

    applied = None
    if applied_row is not None:
        item, referrer = applied_row
        applied = {
            "referrer_display_name": referrer.display_name,
            "referrer_username": referrer.username,
            "code": item.code,
            "status": item.status,
            "bonus_days": item.referred_reward_seconds // DAY,
            "created_at": item.created_at,
            "rewarded_at": item.rewarded_at,
        }

    can_apply = (
        applied is None
        and not user.subscription_active
        and not await _has_paid_activation(db, user.id)
    )

    return {
        "code": code,
        "link_path": f"/?ref={code}",
        "bonus_days": max(0, settings.referral_bonus_days),
        "bonus_seconds": base_bonus,
        "invited_count": int(invited_count),
        "rewarded_count": int(rewarded_count),
        "bonus_seconds_earned": int(bonus_seconds_earned),
        "bonus_days_earned": int(bonus_seconds_earned) // DAY,
        "max_rewards": max_rewards,
        "rewards_left": (
            None if max_rewards == 0 else max(0, max_rewards - int(rewarded_count))
        ),
        "can_apply": can_apply,
        "applied": applied,
        "referrals": referrals,
    }
