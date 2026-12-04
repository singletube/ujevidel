from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import get_db
from app.history_import import import_history as import_user_history
from app.models import User
from app.schemas import HistoryImportRequest, HistoryImportResultOut

router = APIRouter(tags=["imports"])


@router.post("/api/import/history", response_model=HistoryImportResultOut)
async def import_history(
    payload: HistoryImportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Импортирует историю из CSV.

    `dry_run = true` только сопоставляет строки и показывает отчёт, ничего
    не записывая. Повторный импорт обновляет существующие оценки, а не
    создаёт дубликаты.
    """
    try:
        return await import_user_history(
            db,
            current_user.id,
            payload.content,
            dry_run=payload.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
