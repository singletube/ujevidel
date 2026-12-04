from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.referrals import (
    ReferralAlreadyLinked,
    ReferralNotFound,
    ReferralSelf,
    ReferralTooLate,
    apply_referral,
    get_referral_info,
)
from app.schemas import (
    ReferralAppliedOut,
    ReferralApplyRequest,
    ReferralApplyResponse,
    ReferralInfoOut,
)

router = APIRouter(prefix="/api/referrals", tags=["referrals"])


@router.get("/me", response_model=ReferralInfoOut)
async def my_referrals(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Личный реферальный код, ссылка и статистика.

    Для старых аккаунтов код создаётся лениво и сразу сохраняется.
    """
    had_code = bool(current_user.referral_code)
    info = await get_referral_info(db, current_user)
    if not had_code:
        await db.commit()
    return ReferralInfoOut(**info)


@router.post("/apply", response_model=ReferralApplyResponse)
async def apply_referral_code(
    payload: ReferralApplyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Привязывает чужой реферальный код до первой платной активации.

    Повторная привязка, самореферал и попытка после оплаты отклоняются.
    """
    try:
        await apply_referral(db, current_user, payload.code)
    except ReferralNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReferralSelf as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except ReferralAlreadyLinked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ReferralTooLate as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    await db.commit()
    info = await get_referral_info(db, current_user)
    # get_referral_info может лениво создать код гостевому аккаунту.
    await db.commit()
    applied = info["applied"]
    return ReferralApplyResponse(
        message="Реферальный код привязан. Бонус начислится после первой активации подписки.",
        applied=ReferralAppliedOut(**applied),
    )
