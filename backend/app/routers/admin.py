import hmac
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import create_admin_token, get_admin
from app.config import settings
from app.database import get_db
from app.models import SubscriptionCode, SubscriptionEvent, User
from app.rate_limit import AttemptLimit, enforce_attempt_limits
from app.schemas import (
    AdminBatchOut,
    AdminCodeOut,
    AdminGenerateCodesRequest,
    AdminGenerateCodesResponse,
    AdminLoginRequest,
    AdminLoginResponse,
    AdminUserHistoryOut,
    AdminUserOut,
    SubscriptionEventOut,
)
from app.subscription_codes import create_subscription_codes
from app.subscriptions import SUBSCRIPTION_PLANS, is_active, plan_label, public_code

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _require_configured() -> None:
    if not settings.admin_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Админ-панель не настроена: задайте ADMIN_SECRET",
        )


def _user_out(user: User) -> AdminUserOut:
    return AdminUserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        email=user.email,
        subscription_active=is_active(user.subscription_until),
        subscription_until=user.subscription_until,
        created_at=user.created_at,
    )


def _event_out(event: SubscriptionEvent) -> SubscriptionEventOut:
    return SubscriptionEventOut(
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


@router.post("/login", response_model=AdminLoginResponse)
async def admin_login(
    payload: AdminLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Обменивает ADMIN_SECRET на короткоживущий админ-токен."""
    _require_configured()
    client_host = request.client.host if request.client else "unknown"
    await enforce_attempt_limits(
        db,
        [
            AttemptLimit(
                "admin-login-ip",
                client_host,
                settings.admin_login_attempts,
                settings.admin_login_window_seconds,
            )
        ],
    )
    if not hmac.compare_digest(
        payload.secret.encode("utf-8"),
        settings.admin_secret.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный секрет",
        )
    return AdminLoginResponse(access_token=create_admin_token())


@router.get("/subscriptions/batches", response_model=list[AdminBatchOut])
async def list_code_batches(
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    """Сводка по партиям: сколько всего, погашено и свободно."""
    total_expr = func.count(SubscriptionCode.id)
    used_expr = func.count(SubscriptionCode.activated_at)
    result = await db.execute(
        select(
            SubscriptionCode.batch,
            total_expr,
            used_expr,
            func.max(SubscriptionCode.created_at),
        )
        .group_by(SubscriptionCode.batch)
        .order_by(func.max(SubscriptionCode.created_at).desc())
    )
    batches: list[AdminBatchOut] = []
    for batch, total, used, _created in result.all():
        batches.append(
            AdminBatchOut(
                batch=batch,
                total=int(total),
                used=int(used),
                free=int(total) - int(used),
            )
        )
    return batches


@router.get("/subscriptions/codes", response_model=list[AdminCodeOut])
async def list_subscription_codes(
    state: Literal["all", "free", "used"] = Query(default="all"),
    batch: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(SubscriptionCode, User.username)
        .outerjoin(User, User.id == SubscriptionCode.activated_by_user_id)
        .order_by(SubscriptionCode.created_at.desc(), SubscriptionCode.id.desc())
    )
    if state == "free":
        query = query.where(SubscriptionCode.activated_at.is_(None))
    elif state == "used":
        query = query.where(SubscriptionCode.activated_at.is_not(None))
    if batch:
        query = query.where(SubscriptionCode.batch == batch)
    query = query.limit(limit).offset(offset)

    result = await db.execute(query)
    return [
        AdminCodeOut(
            id=item.id,
            code_masked=item.code_masked or "****",
            plan=item.plan,
            plan_label=plan_label(item.plan),
            duration_seconds=item.duration_seconds,
            batch=item.batch,
            is_used=item.is_used,
            activated_at=item.activated_at,
            activated_by_user_id=item.activated_by_user_id,
            activated_by_username=username,
            created_at=item.created_at,
        )
        for item, username in result.all()
    ]


@router.post(
    "/subscriptions/codes",
    response_model=AdminGenerateCodesResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_subscription_codes(
    payload: AdminGenerateCodesRequest,
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    _require_configured()
    if payload.plan not in SUBSCRIPTION_PLANS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неизвестный тариф",
        )
    batch = payload.batch.strip() if payload.batch else None
    created = await create_subscription_codes(
        db, payload.plan, payload.count, batch or None
    )
    await db.commit()
    return AdminGenerateCodesResponse(
        plan=payload.plan,
        plan_label=plan_label(payload.plan),
        count=len(created),
        codes=[item.code for item in created],
    )


@router.delete("/subscriptions/codes/{code_id}")
async def revoke_subscription_code(
    code_id: int,
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Удаляет неиспользованный код по его id.

    Отзыв по id, а не по тексту кода: полного кода в БД нет (только хеш),
    да и админка не должна знать секрет. Погашенные коды не отзываются.
    """
    result = await db.execute(
        select(SubscriptionCode)
        .where(SubscriptionCode.id == code_id)
        .with_for_update()
    )
    subscription_code = result.scalar_one_or_none()
    if subscription_code is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Код не найден",
        )
    if subscription_code.activated_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Код уже активирован, отзывать историю нельзя",
        )
    await db.delete(subscription_code)
    await db.commit()
    return {"status": "deleted", "id": code_id}


@router.get("/users", response_model=list[AdminUserOut])
async def search_users(
    query: str = Query(default="", max_length=120),
    limit: int = Query(default=20, ge=1, le=100),
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(User).order_by(User.created_at.desc()).limit(limit)
    text = query.strip()
    if text:
        conditions = [
            User.username.ilike(f"%{text}%"),
            User.display_name.ilike(f"%{text}%"),
            User.email.ilike(f"%{text}%"),
        ]
        if text.isdigit():
            conditions.append(User.id == int(text))
        stmt = stmt.where(or_(*conditions))
    result = await db.execute(stmt)
    return [_user_out(user) for user in result.scalars().all()]


@router.get("/users/{user_id}/history", response_model=AdminUserHistoryOut)
async def get_user_history(
    user_id: int,
    _: dict = Depends(get_admin),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        )
    result = await db.execute(
        select(SubscriptionEvent)
        .where(SubscriptionEvent.user_id == user_id)
        .order_by(SubscriptionEvent.created_at.desc(), SubscriptionEvent.id.desc())
        .limit(200)
    )
    events = [_event_out(event) for event in result.scalars().all()]
    return AdminUserHistoryOut(user=_user_out(user), events=events)
