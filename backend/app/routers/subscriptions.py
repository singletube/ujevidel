from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import SubscriptionEvent, User
from app.rate_limit import AttemptLimit, enforce_attempt_limits
from app.schemas import (
    SubscriptionActivateRequest,
    SubscriptionActivateResponse,
    SubscriptionEventOut,
    SubscriptionPlanOut,
    SubscriptionStatusOut,
)
from app.subscription_activation import (
    CodeAlreadyActivated,
    CodeNotFound,
    activate_subscription,
)
from app.subscriptions import (
    SUBSCRIPTION_PLANS,
    is_active,
    plan_label,
    public_code,
    remaining_seconds,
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


@router.get("/history", response_model=list[SubscriptionEventOut])
async def get_subscription_history(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """История активаций и продлений текущего пользователя, новые сверху."""
    result = await db.execute(
        select(SubscriptionEvent)
        .where(SubscriptionEvent.user_id == current_user.id)
        .order_by(SubscriptionEvent.created_at.desc(), SubscriptionEvent.id.desc())
        .limit(limit)
    )
    events = result.scalars().all()
    return [
        SubscriptionEventOut(
            id=event.id,
            plan=event.plan,
            plan_label=plan_label(event.plan),
            duration_seconds=event.duration_seconds,
            kind=event.kind,
            code=public_code(event.code),
            batch=event.batch,
            previous_until=event.previous_until,
            new_until=event.new_until,
            created_at=event.created_at,
        )
        for event in events
    ]


@router.post("/activate", response_model=SubscriptionActivateResponse)
async def activate_subscription_code(
    payload: SubscriptionActivateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Погашает код активации и продлевает подписку.

    Сама логика вынесена в `activate_subscription`: её же использует
    Telegram-бот, у которого собственные аккаунты. Здесь остаются только
    HTTP-лимиты и преобразование ошибок в статусы.
    """
    # Защита от перебора: лимит на пользователя и отдельный, более мягкий —
    # на IP (у одного человека может быть несколько аккаунтов за NAT).
    # Счётчики в БД, поэтому лимит общий для всех воркеров.
    client_host = request.client.host if request.client else "unknown"
    await enforce_attempt_limits(
        db,
        [
            AttemptLimit(
                "subscription-user",
                str(current_user.id),
                settings.subscription_code_attempts,
                settings.subscription_code_window_seconds,
            ),
            AttemptLimit(
                "subscription-ip",
                client_host,
                settings.subscription_code_attempts * 10,
                settings.subscription_code_window_seconds,
            ),
        ],
    )

    try:
        result = await activate_subscription(db, current_user, payload.code)
    except CodeNotFound:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Код не найден. Проверьте раскладку и дефисы.",
        )
    except CodeAlreadyActivated:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Этот код уже был активирован",
        )

    reward = result.reward
    referral_message = None
    if reward.referred_seconds > 0:
        if reward.referrer_seconds > 0:
            referral_message = (
                f"Вам и пригласившему начислено по {reward.referred_days} дн. "
                "за первую активацию."
            )
        else:
            referral_message = (
                f"Вам начислено {reward.referred_days} дн. "
                "Пригласивший достиг лимита наград."
            )

    await db.commit()
    await db.refresh(current_user)

    return SubscriptionActivateResponse(
        message=f"Подписка активирована: {plan_label(result.plan)}",
        activated_plan=result.plan,
        activated_plan_label=plan_label(result.plan),
        subscription_until=current_user.subscription_until,
        remaining_seconds=remaining_seconds(current_user.subscription_until),
        active=is_active(current_user.subscription_until),
        referral_bonus_seconds=reward.referred_seconds,
        referral_bonus_days=reward.referred_days,
        referral_message=referral_message,
    )
