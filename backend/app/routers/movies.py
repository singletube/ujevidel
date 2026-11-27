from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import get_current_user
from app.database import get_db
from app.models import Movie, User, UserRating
from app.schemas import (
    CRITERIA_LABELS,
    CollectionItemOut,
    MovieOut,
    RateMovieRequest,
    RateMovieResponse,
    UserRatingOut,
)

router = APIRouter(prefix="/api/movies", tags=["movies"])


def _compute_criteria_prompt(
    movie: Movie,
    payload: RateMovieRequest,
) -> str | None:
    """
    Определяет, нужно ли спросить пользователя по тегам критериев:
    - Если уже передал критерии — не спрашиваем повторно.
    - Если статус не watched — не спрашиваем.
    - Сравниваем оценку пользователя со средней оценкой фильма (КП/IMDb) или порогами >= 8 / <= 5.
    """
    if payload.status != "watched":
        return None
    if payload.liked_criteria or payload.disliked_criteria:
        return None

    # Определяем условную числовую оценку (если только свайп без числа — не допрашиваем, либо только при явной оценке)
    if payload.score is None:
        return None

    baseline_scores = [s for s in (movie.kp_rating, movie.imdb_rating) if s is not None]
    baseline = sum(baseline_scores) / len(baseline_scores) if baseline_scores else 7.0

    if payload.score >= 8.0 or (payload.score - baseline) >= 1.5:
        return "positive"
    if payload.score <= 5.0 or (baseline - payload.score) >= 1.5:
        return "negative"
    return None


@router.get("/deck", response_model=list[MovieOut])
async def get_rating_deck(
    limit: int = Query(default=20, ge=1, le=50),
    search: str = Query(default=""),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает стопку фильмов, которые пользователь еще не оценивал и не отмечал.
    """
    rated_subq = select(UserRating.movie_id).where(UserRating.user_id == current_user.id)
    stmt = select(Movie).where(Movie.id.not_in(rated_subq))

    if search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(
            (Movie.title_ru.ilike(q)) | (Movie.title_orig.ilike(q))
        )

    stmt = stmt.order_by(
        desc(Movie.imdb_votes.is_not(None)),
        desc(Movie.imdb_votes),
        desc(Movie.imdb_rating),
    ).limit(limit)

    result = await db.execute(stmt)
    movies = result.scalars().all()
    return [MovieOut.model_validate(m) for m in movies]


@router.get("/collection", response_model=list[CollectionItemOut])
async def get_user_collection(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(UserRating)
        .options(selectinload(UserRating.movie))
        .where(UserRating.user_id == current_user.id)
        .order_by(desc(UserRating.updated_at))
    )
    if status_filter:
        stmt = stmt.where(UserRating.status == status_filter)

    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [
        CollectionItemOut(
            movie=MovieOut.model_validate(r.movie),
            rating=UserRatingOut.model_validate(r),
        )
        for r in rows
    ]


@router.post("/{movie_id}/rate", response_model=RateMovieResponse)
async def rate_movie(
    movie_id: int,
    payload: RateMovieRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    movie_res = await db.execute(select(Movie).where(Movie.id == movie_id))
    movie = movie_res.scalar_one_or_none()
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Фильм не найден")

    # Валидируем ключи критериев
    valid_liked = [c for c in payload.liked_criteria if c in CRITERIA_LABELS]
    valid_disliked = [c for c in payload.disliked_criteria if c in CRITERIA_LABELS]

    # Если передана числовая оценка, но не передан quick_verdict — выводим автоматически
    quick_verdict = payload.quick_verdict
    if payload.status == "watched" and quick_verdict is None and payload.score is not None:
        quick_verdict = "like" if payload.score >= 6.5 else "dislike"

    existing_res = await db.execute(
        select(UserRating).where(
            UserRating.user_id == current_user.id,
            UserRating.movie_id == movie_id,
        )
    )
    rating = existing_res.scalar_one_or_none()

    if rating is None:
        rating = UserRating(
            user_id=current_user.id,
            movie_id=movie_id,
            status=payload.status,
            quick_verdict=quick_verdict,
            score=payload.score,
            liked_criteria=valid_liked,
            disliked_criteria=valid_disliked,
        )
        db.add(rating)
    else:
        rating.status = payload.status
        rating.quick_verdict = quick_verdict
        if payload.score is not None:
            rating.score = payload.score
        if valid_liked or payload.liked_criteria == []:
            rating.liked_criteria = valid_liked
        if valid_disliked or payload.disliked_criteria == []:
            rating.disliked_criteria = valid_disliked

    await db.commit()
    await db.refresh(rating)

    ask_feedback = _compute_criteria_prompt(movie, payload)
    return RateMovieResponse(
        rating=UserRatingOut.model_validate(rating),
        ask_criteria_feedback=ask_feedback,
    )
