import random
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import create_access_token, get_current_user, hash_password, verify_password
from app.database import get_db
from app.models import User
from app.referrals import (
    ensure_referral_code,
    find_user_by_referral_code,
    link_referral,
)
from app.schemas import AuthResponse, UserLoginRequest, UserPublic, UserRegisterRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])

AVATAR_PALETTE = [
    "#6366f1",
    "#ec4899",
    "#10b981",
    "#f59e0b",
    "#06b6d4",
    "#8b5cf6",
    "#ef4444",
]


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: UserRegisterRequest, db: AsyncSession = Depends(get_db)):
    username = payload.username.strip().lower()
    email = payload.email.strip().lower()

    existing = await db.execute(
        select(User).where(or_(User.username == username, User.email == email))
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь с таким логином или email уже существует",
        )

    # Реферальный код проверяем до создания аккаунта: неверная ссылка не
    # должна оставлять «полузарегистрированного» пользователя.
    referrer: User | None = None
    raw_referral = (payload.referral_code or "").strip()
    if raw_referral:
        referrer = await find_user_by_referral_code(db, raw_referral)
        if referrer is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Реферальный код не найден",
            )
        if referrer.username == username or referrer.email == email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя использовать свой реферальный код",
            )

    user = User(
        username=username,
        email=email,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        avatar_color=random.choice(AVATAR_PALETTE),
    )
    db.add(user)
    await db.flush()
    await ensure_referral_code(db, user)
    if referrer is not None:
        await link_referral(db, referrer, user, source="registration")

    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id, user.username)
    return AuthResponse(access_token=token, user=UserPublic.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(payload: UserLoginRequest, db: AsyncSession = Depends(get_db)):
    ident = payload.username_or_email.strip().lower()
    result = await db.execute(
        select(User).where(or_(User.username == ident, User.email == ident))
    )
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )

    token = create_access_token(user.id, user.username)
    return AuthResponse(access_token=token, user=UserPublic.model_validate(user))


@router.get("/me", response_model=UserPublic)
async def me(current_user: User = Depends(get_current_user)):
    return UserPublic.model_validate(current_user)
