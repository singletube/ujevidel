from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user, require_active_subscription
from app.database import get_db
from app.models import User
from app.schemas import RecommendationItemOut, TasteProfileOut
from app.search_utils import parse_search_intent
from ml.recommender import (
    _load_trained_model,
    build_taste_profile,
    clear_user_vector_cache,
    recommend_for_user,
)
from ml.ranker import clear_ranker_cache
from ml.train_two_tower import train_and_update_embeddings

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


@router.get("/personal", response_model=list[RecommendationItemOut])
async def get_personal_recommendations(
    q: str = Query(default="", description="Запрос по вайбу, например: осенний, мрачный"),
    min_kp: float | None = Query(default=None, ge=0, le=10),
    min_imdb: float | None = Query(default=None, ge=0, le=10),
    genre: str | None = Query(default=None),
    year_from: int | None = Query(default=None),
    year_to: int | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=40),
    current_user: User = Depends(require_active_subscription),
    db: AsyncSession = Depends(get_db),
):
    # «советские комедии», «американский триллер» и т.п.: страна и жанр
    # становятся жёсткими фильтрами, а в вайб-запрос уходит только атмосфера.
    intent = parse_search_intent(q)
    resolved_genre = genre
    if not resolved_genre and intent.genres:
        resolved_genre = intent.genres[0]
    resolved_country = intent.countries[0] if intent.countries else None

    return await recommend_for_user(
        db=db,
        user_id=current_user.id,
        vibe_query=intent.cleaned or q,
        min_kp=min_kp,
        min_imdb=min_imdb,
        genre=resolved_genre,
        country=resolved_country,
        year_from=year_from,
        year_to=year_to,
        limit=limit,
    )


@router.get("/taste-profile", response_model=TasteProfileOut)
async def get_taste_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await build_taste_profile(db=db, user_id=current_user.id)


@router.post("/retrain")
async def retrain_neural_model(
    current_user: User = Depends(require_active_subscription),
    db: AsyncSession = Depends(get_db),
):
    metrics = await train_and_update_embeddings(db=db, epochs=12)
    _load_trained_model.cache_clear()
    clear_user_vector_cache()
    clear_ranker_cache()
    return {
        "status": "ok",
        "triggered_by": current_user.username,
        **metrics,
    }
