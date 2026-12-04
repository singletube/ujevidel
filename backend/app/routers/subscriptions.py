from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import SubscriptionCode, SubscriptionEvent, User
from app.notifications import notify_referral_bonus
from app.rate_limit import AttemptLimit, enforce_attempt_limits
from app.referrals import reward_referral_on_activation
from app.schemas import (
    SubscriptionActivateRequest,
    SubscriptionActivateResponse,
    SubscriptionEventOut,
    SubscriptionPlanOut,
    SubscriptionStatusOut,
)
from app.subscriptions import (
    SUBSCRIPTION_PLANS,
    hash_code,
    is_active,
    mask_code,
    normalize_code,
    plan_label,
    public_code,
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
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Погашает код активации и продлевает подписку.

    Одноразовость обеспечивается блокировкой строки кода: два параллельных
    запроса не смогут погасить один и тот же код. Продление идёт от конца
    текущей подписки, если она ещё активна.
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

    code_hash = hash_code(payload.code)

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
        legacy_code = normalize_code(payload.code)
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
    previous_until = current_user.subscription_until
    new_until = subscription_end(
        previous_until,
        subscription_code.duration_seconds,
        now=now,
    )
    event_kind = "extension" if is_active(previous_until, now=now) else "activation"

    current_user.subscription_until = new_until
    subscription_code.activated_at = now
    subscription_code.activated_by_user_id = current_user.id
    # Чек пишется в той же транзакции: история не расходится с состоянием.
    db.add(
        SubscriptionEvent(
            user_id=current_user.id,
            code_id=subscription_code.id,
            code=public_code(subscription_code.code_masked or payload.code),
            batch=subscription_code.batch,
            plan=subscription_code.plan,
            duration_seconds=subscription_code.duration_seconds,
            kind=event_kind,
            previous_until=previous_until,
            new_until=new_until,
        )
    )

    # Первая платная активация приглашённого запускает реферальный бонус.
    # Начисление идёт в той же транзакции, чтобы подписка и история совпадали.
    reward = await reward_referral_on_activation(db, current_user, now=now)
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

    # Уведомления шлём после коммита и не в запросной транзакции: сбой
    # Telegram не должен откатывать активацию или задерживать ответ.
    if (
        reward.referral_id is not None
        and reward.referrer_id is not None
        and (reward.referred_seconds > 0 or reward.referrer_seconds > 0)
    ):
        background_tasks.add_task(
            notify_referral_bonus,
            reward.referral_id,
            reward.referrer_id,
            current_user.id,
            reward.referred_seconds,
            reward.referrer_seconds,
        )

    return SubscriptionActivateResponse(
        message=f"Подписка активирована: {plan_label(subscription_code.plan)}",
        activated_plan=subscription_code.plan,
        activated_plan_label=plan_label(subscription_code.plan),
        subscription_until=current_user.subscription_until,
        remaining_seconds=remaining_seconds(current_user.subscription_until),
        active=is_active(current_user.subscription_until),
        referral_bonus_seconds=reward.referred_seconds,
        referral_bonus_days=reward.referred_days,
        referral_message=referral_message,
    )
