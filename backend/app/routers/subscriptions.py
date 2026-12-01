from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.models import SubscriptionCode, User
from app.schemas import (
    SubscriptionActivateRequest,
    SubscriptionActivateResponse,
    SubscriptionPlanOut,
    SubscriptionStatusOut,
)
from app.subscriptions import (
    SUBSCRIPTION_PLANS,
    is_active,
    normalize_code,
    plan_label,
    remaining_seconds,
    subscription_end,
    utcnow,
)

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


def _plans_out() -> list[SubscriptionPlanOut]:
    return [
        SubscriptionPlanOut(
            key=key,
            label=str(meta["label"]),
            duration_seconds=int(meta["seconds"]),
        )
        for key, meta in SUBSCRIPTION_PLANS.items()
    ]


@router.get("/plans", response_model=list[SubscriptionPlanOut])
async def list_plans():
    """Публичный список тарифов: длительность, без цен и внутренних деталей."""
    return _plans_out()


@router.get("/status", response_model=SubscriptionStatusOut)
async def get_subscription_status(
    current_user: User = Depends(get_current_user),
):
    return SubscriptionStatusOut(
        active=is_active(current_user.subscription_until),
        subscription_until=current_user.subscription_until,
        remaining_seconds=remaining_seconds(current_user.subscription_until),
        plans=_plans_out(),
    )


@router.post("/activate", response_model=SubscriptionActivateResponse)
async def activate_subscription_code(
    payload: SubscriptionActivateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Погашает код активации и продлевает подписку.

    Одноразовость обеспечивается блокировкой строки кода: два параллельных
    запроса не смогут погасить один и тот же код. Продление идёт от конца
    текущей подписки, если она ещё активна.
    """
    code = normalize_code(payload.code)

    result = await db.execute(
        select(SubscriptionCode)
        .where(SubscriptionCode.code == code)
        .with_for_update()
    )
    subscription_code = result.scalar_one_or_none()
    if subscription_code is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Код не найден. Проверьте раскладку и дефисы.",
        )
    if subscription_code.activated_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Этот код уже был активирован",
        )

    # Блокируем пользователя, чтобы два разных кода не перезаписали друг друга.
    await db.execute(
        select(User.id).where(User.id == current_user.id).with_for_update()
    )

    now = utcnow()
    current_user.subscription_until = subscription_end(
        current_user.subscription_until,
        subscription_code.duration_seconds,
        now=now,
    )
    subscription_code.activated_at = now
    subscription_code.activated_by_user_id = current_user.id
    await db.commit()
    await db.refresh(current_user)

    return SubscriptionActivateResponse(
        message=f"Подписка активирована: {plan_label(subscription_code.plan)}",
        activated_plan=subscription_code.plan,
        activated_plan_label=plan_label(subscription_code.plan),
        subscription_until=current_user.subscription_until,
        remaining_seconds=remaining_seconds(current_user.subscription_until),
        active=is_active(current_user.subscription_until),
    )
