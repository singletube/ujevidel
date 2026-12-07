import random

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import get_current_user
from app.config import ENV_PATH, settings
from app.database import get_db
from app.kp_client import search_and_import_from_kp
from app.models import Movie, User, UserRating
from app.schemas import (
    CRITERIA_LABELS,
    CalibrationStatusOut,
    CalibrationSubmitRequest,
    CalibrationSubmitResponse,
    CollectionItemOut,
    MovieOut,
    RateMovieRequest,
    RateMovieResponse,
    SlotMachineOut,
    UserRatingOut,
)
from app.search_utils import fuzzy_search_movies

router = APIRouter(prefix="/api/movies", tags=["movies"])


def _is_valid_criterion(key: str) -> bool:
    return key in CRITERIA_LABELS or (key.startswith("actor:") and len(key) > 6)


# Порядок жанров для онбординга: сначала максимально разные по настроению,
# чтобы калибровка не свелась к пятнадцати триллерам подряд.
CALIBRATION_GENRE_ORDER = (
    "Драма",
    "Комедия",
    "Триллер",
    "Фантастика",
    "Боевик",
    "Криминал",
    "Приключения",
    "Мелодрама",
    "Ужасы",
    "Фэнтези",
    "Детектив",
    "Анимация",
    "Военный",
    "История",
    "Биография",
    "Семейный",
    "Мюзикл",
)
MIN_CALIBRATION_RATINGS = 5


def _title_root(movie: Movie) -> str:
    """Корень названия без подзаголовка: отсекает сиквелы одной франшизы."""
    return movie.title_ru.split(":")[0].strip().lower()


def _pick_diverse_movies(pool: list[Movie], limit: int) -> list[Movie]:
    """Круговая выборка по жанрам без повторов режиссёров и франшиз."""
    if limit <= 0:
        return []

    buckets: dict[str, list[Movie]] = {}
    for movie in pool:
        genres = movie.genres or []
        genre = next((g for g in CALIBRATION_GENRE_ORDER if g in genres), None)
        if genre is None:
            genre = genres[0] if genres else "Другое"
        buckets.setdefault(genre, []).append(movie)

    ordered = [g for g in CALIBRATION_GENRE_ORDER if g in buckets]
    ordered += [g for g in buckets if g not in ordered]

    picked: list[Movie] = []
    seen_ids: set[int] = set()
    seen_roots: set[str] = set()
    seen_directors: set[str] = set()

    while len(picked) < limit:
        progressed = False
        for genre in ordered:
            bucket = buckets[genre]
            candidate: Movie | None = None
            while bucket:
                movie = bucket.pop(0)
                if movie.id in seen_ids:
                    continue
                root = _title_root(movie)
                director = (movie.directors or [None])[0]
                director_key = director.strip().lower() if director else None
                if root in seen_roots:
                    continue
                if director_key and director_key in seen_directors:
                    continue
                candidate = movie
                break

            if candidate is None:
                continue

            seen_ids.add(candidate.id)
            seen_roots.add(_title_root(candidate))
            director = (candidate.directors or [None])[0]
            if director:
                seen_directors.add(director.strip().lower())
            picked.append(candidate)
            progressed = True
            if len(picked) >= limit:
                break

        if not progressed:
            break
    return picked


def _compute_criteria_prompt(
    movie: Movie,
    payload: RateMovieRequest,
) -> str | None:
    """
    Открывает шторку «Что понравилось / не понравилось» ТОЛЬКО когда оценка вне диапазона 4–7:
    - > 7.0 -> "positive"
    - < 4.0 -> "negative"
    - 4.0..7.0 -> None (не спрашиваем)
    """
    if payload.status != "watched":
        return None
    if payload.liked_criteria or payload.disliked_criteria:
        return None
    if payload.score is None:
        return None

    if payload.score > 7.0:
        return "positive"
    if payload.score < 4.0:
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
    При передаче search используется умный нечеткий поиск (устойчивый к ё/е, падежам и перестановке слов),
    а при малом числе совпадений — авто-импорт из API Кинопоиска (если задан ключ).
    В обычной колоде три из четырёх фильмов — рекомендации нейросети:
    оценивать то, что система уже считает подходящим, полезнее для обучения
    вкуса, а один слот остаётся «обычным» для разнообразия.
    """
    rated_res = await db.execute(
        select(UserRating.movie_id).where(UserRating.user_id == current_user.id)
    )
    rated_ids = set(rated_res.scalars().all())

    if search.strip():
        movies = await fuzzy_search_movies(
            db=db,
            query=search,
            exclude_ids=rated_ids,
            limit=limit,
        )
        if len(movies) < 3 and (settings.kinopoisk_api_key or settings.kinopoisk_dev_key):
            await search_and_import_from_kp(db=db, query=search, limit=8)
            movies = await fuzzy_search_movies(
                db=db,
                query=search,
                exclude_ids=rated_ids,
                limit=limit,
            )
        return [MovieOut.model_validate(m) for m in movies]

    stmt = (
        select(Movie)
        .where(~Movie.title_ru.ilike("%сериал%"))
        .where(Movie.id.not_in(rated_ids) if rated_ids else True)
        .order_by(
            desc(Movie.imdb_votes.is_not(None)),
            desc(Movie.imdb_votes),
            desc(Movie.imdb_rating),
        )
        .limit(limit)
    )

    result = await db.execute(stmt)
    base = [MovieOut.model_validate(m) for m in result.scalars().all()]

    recommended: list[MovieOut] = []
    try:
        # Импорт тяжёлый (torch/модели), поэтому не тянем его на старте API.
        from ml.recommender import recommend_for_user

        items = await recommend_for_user(
            db,
            current_user.id,
            limit=max(12, limit),
        )
        for item in items:
            movie = item.movie
            if movie.id in rated_ids:
                continue
            movie.recommended = True
            recommended.append(movie)
    except Exception:
        # Рекомендации — приятный бонус к колоде, а не условие её работы.
        recommended = []

    return _mix_deck(base, recommended, limit)


def _mix_deck(
    base: list[MovieOut],
    recommended: list[MovieOut],
    limit: int,
) -> list[MovieOut]:
    """Три рекомендации на один обычный фильм: слоты 1–3, 5–7, 9–11 и т.д."""
    base_iter = iter(base)
    rec_iter = iter(recommended)
    seen: set[int] = set()
    result: list[MovieOut] = []

    for index in range(limit):
        prefer_rec = index % 4 != 3
        pools = (rec_iter, base_iter) if prefer_rec else (base_iter, rec_iter)
        picked: MovieOut | None = None
        for pool in pools:
            for movie in pool:
                if movie.id not in seen:
                    picked = movie
                    break
            if picked is not None:
                break
        if picked is None:
            break
        seen.add(picked.id)
        result.append(picked)

    return result



@router.get("/slot", response_model=SlotMachineOut)
async def spin_slot_machine(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    «Однорукий бандит»: выпадают случайные жанр, год и страна, а к ним —
    фильм, который пользователь ещё не оценивал. Значения берутся из самого
    фильма, поэтому результат всегда согласован.
    """
    rated_res = await db.execute(
        select(UserRating.movie_id).where(UserRating.user_id == current_user.id)
    )
    rated_ids = set(rated_res.scalars().all())

    base_filters = [
        ~Movie.title_ru.ilike("%сериал%"),
        Movie.id.not_in(rated_ids) if rated_ids else True,
    ]
    movie = (
        await db.execute(
            select(Movie)
            .where(
                *base_filters,
                (Movie.kp_rating.is_not(None)) | (Movie.imdb_rating.is_not(None)),
            )
            .order_by(func.random())
            .limit(1)
        )
    ).scalar_one_or_none()
    if movie is None:
        movie = (
            await db.execute(
                select(Movie)
                .where(*base_filters)
                .order_by(func.random())
                .limit(1)
            )
        ).scalar_one_or_none()
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Не осталось фильмов для рулетки",
        )

    genres = [g for g in (movie.genres or []) if g] or ["Кино"]
    countries = [c for c in (movie.countries or []) if c] or ["Мир"]
    return SlotMachineOut(
        genre=random.choice(genres),
        year=movie.release_year,
        country=random.choice(countries),
        movie=MovieOut.model_validate(movie),
    )


class KpKeyRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)
    provider: str = Field(default="unofficial")


@router.get("/kp-status")
async def get_kp_status():
    return {"configured": bool(settings.kinopoisk_api_key or settings.kinopoisk_dev_key)}


@router.post("/kp-key")
async def save_kp_key(
    payload: KpKeyRequest,
    current_user: User = Depends(get_current_user),
):
    key = payload.api_key.strip()
    env_var = "KINOPOISK_DEV_KEY" if payload.provider == "dev" else "KINOPOISK_API_KEY"
    # Проверяем валидность ключа тестовым запросом
    async with httpx.AsyncClient(timeout=8.0) as client:
        if payload.provider == "dev":
            r = await client.get(
                "https://api.kinopoisk.dev/v1.4/movie/search",
                headers={"X-API-KEY": key},
                params={"query": "Брат", "limit": 1},
            )
            settings.kinopoisk_dev_key = key
        else:
            r = await client.get(
                "https://kinopoiskapiunofficial.tech/api/v2.1/films/search-by-keyword",
                headers={"X-API-KEY": key},
                params={"keyword": "Брат", "page": 1},
            )
            settings.kinopoisk_api_key = key
        if r.status_code in (401, 403):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="API-ключ Кинопоиска не принят (401/403)",
            )

    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
        updated = False
        new_lines = []
        for line in lines:
            if line.startswith(f"{env_var}="):
                new_lines.append(f"{env_var}={key}")
                updated = True
            else:
                new_lines.append(line)
        if not updated:
            new_lines.append(f"{env_var}={key}")
        ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    return {"status": "ok", "configured": True}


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


@router.get("/calibration/status", response_model=CalibrationStatusOut)
async def get_calibration_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Нужна ли пользователю быстрая калибровка вкуса при входе."""
    rated_count = await db.scalar(
        select(func.count())
        .select_from(UserRating)
        .where(
            UserRating.user_id == current_user.id,
            UserRating.status.in_(("watched", "watchlist")),
        )
    )
    count = int(rated_count or 0)
    return CalibrationStatusOut(
        rated_count=count,
        min_ratings=MIN_CALIBRATION_RATINGS,
        needs_calibration=count < MIN_CALIBRATION_RATINGS,
    )


@router.get("/calibration", response_model=list[MovieOut])
async def get_calibration_deck(
    limit: int = Query(default=15, ge=5, le=30),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Колода для онбординга: популярные, но разные по жанрам фильмы,
    которых пользователь ещё не оценивал.
    """
    rated_res = await db.execute(
        select(UserRating.movie_id).where(UserRating.user_id == current_user.id)
    )
    rated_ids = set(rated_res.scalars().all())

    stmt = (
        select(Movie)
        .where(~Movie.title_ru.ilike("%сериал%"))
        .where(Movie.imdb_rating.is_not(None))
        .where(Movie.imdb_rating >= 6.0)
        .where(Movie.id.not_in(rated_ids) if rated_ids else True)
        .order_by(
            Movie.imdb_votes.desc().nullslast(),
            Movie.imdb_rating.desc().nullslast(),
        )
        .limit(max(limit * 20, 120))
    )
    pool = list((await db.execute(stmt)).scalars().all())

    picked = _pick_diverse_movies(pool, limit)
    if len(picked) < limit:
        chosen = {m.id for m in picked}
        for movie in pool:
            if movie.id in chosen:
                continue
            picked.append(movie)
            chosen.add(movie.id)
            if len(picked) >= limit:
                break

    return [MovieOut.model_validate(m) for m in picked]


@router.post("/calibration", response_model=CalibrationSubmitResponse)
async def submit_calibration(
    payload: CalibrationSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Пакетно сохраняет оценки онбординга и сбрасывает кэши рекомендаций."""
    movie_ids = {item.movie_id for item in payload.ratings}
    movies_res = await db.execute(select(Movie).where(Movie.id.in_(movie_ids)))
    movies_by_id = {m.id: m for m in movies_res.scalars().all()}

    saved = 0
    skipped = 0
    seen_movie_ids: set[int] = set()
    for item in payload.ratings:
        if item.movie_id in seen_movie_ids:
            skipped += 1
            continue
        seen_movie_ids.add(item.movie_id)

        movie = movies_by_id.get(item.movie_id)
        if movie is None:
            skipped += 1
            continue

        await _apply_rating(
            db,
            current_user.id,
            movie,
            RateMovieRequest(
                status=item.status,
                quick_verdict=item.quick_verdict,
                score=item.score,
            ),
        )
        saved += 1

    if saved:
        await db.commit()
        # Новые оценки должны сразу попасть в вектор вкуса и персональный ранкер.
        from ml.recommender import clear_user_vector_cache

        clear_user_vector_cache()
    else:
        await db.rollback()

    return CalibrationSubmitResponse(saved=saved, skipped=skipped)


async def _apply_rating(
    db: AsyncSession,
    user_id: int,
    movie: Movie,
    payload: RateMovieRequest,
) -> UserRating:
    """
    Создаёт или обновляет оценку пользователя без коммита.

    Вынесено из эндпоинта, чтобы онбординг-калибровка сохраняла пачку
    оценок одним коммитом и с той же валидацией критериев.
    """
    # Валидируем ключи критериев и актеров actor:<Name> (None означает "не трогать существующие при обновлении")
    valid_liked = (
        [c for c in payload.liked_criteria if _is_valid_criterion(c)]
        if payload.liked_criteria is not None
        else None
    )
    valid_disliked = (
        [c for c in payload.disliked_criteria if _is_valid_criterion(c)]
        if payload.disliked_criteria is not None
        else None
    )

    # Если передана числовая оценка, но не передан quick_verdict — выводим автоматически
    quick_verdict = payload.quick_verdict
    if payload.status != "watched":
        quick_verdict = None
    elif quick_verdict is None and payload.score is not None:
        quick_verdict = "like" if payload.score >= 6.5 else "dislike"

    existing_res = await db.execute(
        select(UserRating).where(
            UserRating.user_id == user_id,
            UserRating.movie_id == movie.id,
        )
    )
    rating = existing_res.scalar_one_or_none()

    if rating is None:
        rating = UserRating(
            user_id=user_id,
            movie_id=movie.id,
            status=payload.status,
            quick_verdict=quick_verdict,
            score=None if (payload.status != "watched" or payload.clear_score) else payload.score,
            liked_criteria=valid_liked or [] if payload.status == "watched" else [],
            disliked_criteria=valid_disliked or [] if payload.status == "watched" else [],
        )
        db.add(rating)
    else:
        rating.status = payload.status
        if payload.status != "watched":
            rating.quick_verdict = None
            rating.score = None
            rating.liked_criteria = []
            rating.disliked_criteria = []
        else:
            rating.quick_verdict = quick_verdict
            if payload.clear_score:
                rating.score = None
            elif payload.score is not None:
                rating.score = payload.score
            if valid_liked is not None:
                rating.liked_criteria = valid_liked
            if valid_disliked is not None:
                rating.disliked_criteria = valid_disliked

    return rating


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

    rating = await _apply_rating(db, current_user.id, movie, payload)
    await db.commit()
    await db.refresh(rating)

    ask_feedback = _compute_criteria_prompt(movie, payload)
    return RateMovieResponse(
        rating=UserRatingOut.model_validate(rating),
        ask_criteria_feedback=ask_feedback,
    )


@router.delete("/{movie_id}/rate")
async def delete_movie_rating(
    movie_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    existing_res = await db.execute(
        select(UserRating).where(
            UserRating.user_id == current_user.id,
            UserRating.movie_id == movie_id,
        )
    )
    rating = existing_res.scalar_one_or_none()
    if rating is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Оценка не найдена")
    await db.delete(rating)
    await db.commit()
    return {"status": "deleted", "movie_id": movie_id}


@router.get("/{movie_id}/poster")
async def get_movie_poster_redirect(
    movie_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Динамически отдает редирект на постер Кинопоиска без локального хранения картинок.
    Если у фильма еще нет kp_id, но задан KINOPOISK_API_KEY, находит kp_id на лету.
    """
    movie_res = await db.execute(select(Movie).where(Movie.id == movie_id))
    movie = movie_res.scalar_one_or_none()
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Фильм не найден")

    if movie.poster_url:
        return RedirectResponse(url=movie.poster_url)

    if not movie.kp_id and settings.kinopoisk_api_key and movie.imdb_id:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                kr = await client.get(
                    "https://kinopoiskapiunofficial.tech/api/v2.2/films",
                    headers={"X-API-KEY": settings.kinopoisk_api_key},
                    params={"imdbId": movie.imdb_id},
                )
                if kr.status_code == 200:
                    items = kr.json().get("items", [])
                    if items and items[0].get("kinopoiskId"):
                        movie.kp_id = int(items[0]["kinopoiskId"])
                        await db.commit()
        except Exception:
            pass

    if movie.kp_id:
        return RedirectResponse(url=f"https://st.kp.yandex.net/images/film_big/{movie.kp_id}.jpg")

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Постер не найден")
