from collections import Counter, defaultdict
from functools import lru_cache

import numpy as np
import torch
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FavoriteActor, Movie, UserRating
from app.people import display_person_name, person_key
from app.schemas import CRITERIA_LABELS, MovieOut, RecommendationItemOut, TasteProfileOut, TasteStatItem
from app.search_utils import country_condition, extract_stems, movie_matches_country, normalize_ru
from ml.device import get_compute_device, get_device_label
from ml.features import (
    PersonWeights,
    compute_person_weights,
    heuristic_taste_score,
    preference_pair,
    preference_signal,
)
from ml.models.two_tower import ITEM_EMB_DIM, NUM_CRITERIA, MovieTwoTowerNet
from ml.personal import PersonalRanker, train_personal_ranker
from ml.ranker import (
    build_ranker_features,
    predict_taste_score_from_features,
)
from ml.train_two_tower import CHECKPOINT_PATH, MAX_HISTORY, movie_to_tensors
from ml.vibe_encoder import VIBE_CONCEPTS, encode_vibe_query, hf_vibe_active


@lru_cache(maxsize=1)
def _load_trained_model() -> MovieTwoTowerNet | None:
    if not CHECKPOINT_PATH.exists():
        return None
    try:
        device = get_compute_device()
        model = MovieTwoTowerNet(emb_dim=ITEM_EMB_DIM).to(device)
        state = torch.load(CHECKPOINT_PATH, map_location=device, weights_only=True)
        model.load_state_dict(state)
        model.eval()
        return model
    except Exception:
        return None


def _model_temperature() -> float:
    """Возвращает обученную температуру логитов (или разумный дефолт)."""
    model = _load_trained_model()
    if model is None:
        return 3.5
    try:
        return float(model.logit_scale.detach().clamp(0.5, 20.0))
    except Exception:
        return 3.5


async def _load_favorite_actor_keys(
    db: AsyncSession,
    user_ids: list[int],
) -> dict[int, set[str]]:
    """Возвращает {user_id: {нормализованные имена любимых актеров}}."""
    if not user_ids:
        return {}
    res = await db.execute(
        select(FavoriteActor).where(FavoriteActor.user_id.in_(user_ids))
    )
    result: dict[int, set[str]] = defaultdict(set)
    for actor in res.scalars().all():
        result[actor.user_id].add(actor.name_key)
        # Новые записи сравниваем по каноническому ключу, старые — по name_key.
        canonical = person_key(actor.name)
        if canonical:
            result[actor.user_id].add(canonical)
    return result


def _rank_key(item: RecommendationItemOut) -> tuple[int, int, float]:
    """
    Сортировка рекомендаций: сначала по отображаемому проценту совпадения,
    а при равном проценте — по числу любимых актеров в фильме.
    """
    return (round(item.match_score * 100), item.favorite_actor_hits, item.match_score)


# --- ANN-поиск кандидатов -------------------------------------------------
# HNSW-поиск приблизительный, поэтому берём с запасом и потом точно
# пересчитываем весь скор. Для маленькой базы это всё равно быстрее, чем
# каждый раз читать и скорить все фильмы.
ANN_OVERFETCH = 25
ANN_MIN_CANDIDATES = 400
ANN_MAX_CANDIDATES = 2400

# Кэш user_vec: ключ — user_id, значение — (подпись оценок, вектор).
# Подпись включает mtime checkpoint, поэтому переобучение автоматически
# инвалидирует кэш.
_USER_VEC_CACHE: dict[int, tuple[tuple, np.ndarray]] = {}
_USER_VEC_CACHE_MAX = 1024

# Персональные ранкеры: user_id -> (подпись истории, модель или None, вес).
_PERSONAL_CACHE: dict[int, tuple[tuple, PersonalRanker | None, float]] = {}
_PERSONAL_CACHE_MAX = 1024


def _checkpoint_token() -> int:
    try:
        return CHECKPOINT_PATH.stat().st_mtime_ns
    except OSError:
        return 0


def clear_user_vector_cache() -> None:
    _USER_VEC_CACHE.clear()
    _PERSONAL_CACHE.clear()


def _ratings_signature(ratings: list[UserRating]) -> tuple:
    """Подпись истории: меняется при любой правке оценки или переобучении."""
    history = [
        r for r in ratings if r.status in ("watched", "watchlist")
    ]
    history.sort(key=lambda r: (r.updated_at, r.id), reverse=True)
    return (
        _checkpoint_token(),
        tuple(
            (
                r.movie_id,
                r.status,
                r.updated_at.isoformat() if r.updated_at else "",
                r.score,
                r.quick_verdict,
                tuple(r.liked_criteria or []),
                tuple(r.disliked_criteria or []),
            )
            for r in history[:MAX_HISTORY]
        ),
    )


def _movie_filter_conditions(
    *,
    min_kp: float | None = None,
    min_imdb: float | None = None,
    genre: str | None = None,
    country: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    exclude_ids: set[int] | None = None,
    restrict_ids: list[int] | None = None,
) -> list:
    conditions = []
    if exclude_ids and len(exclude_ids) <= 2000:
        # Огромный NOT IN бьёт по плану запроса; в этом случае просмотренное
        # всё равно отфильтруется на этапе точного скоринга.
        conditions.append(Movie.id.not_in(list(exclude_ids)))
    if restrict_ids is not None:
        conditions.append(Movie.id.in_(restrict_ids))
    if min_kp is not None:
        conditions.append(func.coalesce(Movie.kp_rating, 0.0) >= min_kp)
    if min_imdb is not None:
        conditions.append(func.coalesce(Movie.imdb_rating, 0.0) >= min_imdb)
    if genre and genre.strip():
        # Жанры лежат в JSONB-массиве; сравниваем без учёта регистра.
        needle = f'"{genre.strip().lower()}"'
        conditions.append(
            func.lower(cast(Movie.genres, String)).contains(needle, autoescape=True)
        )
    if country and country.strip():
        conditions.append(country_condition(country.strip()))
    if year_from is not None:
        conditions.append(Movie.release_year >= year_from)
    if year_to is not None:
        conditions.append(Movie.release_year <= year_to)
    return conditions


async def _load_movies_by_ids(db: AsyncSession, movie_ids: set[int] | list[int]) -> list[Movie]:
    if not movie_ids:
        return []
    res = await db.execute(select(Movie).where(Movie.id.in_(list(movie_ids))))
    return list(res.scalars().all())


async def _ann_movies(
    db: AsyncSession,
    column,
    vector: np.ndarray,
    conditions: list,
    k: int,
) -> list[Movie]:
    """Top-k по косинусному расстоянию. Ошибку индекса/оператора не роняем."""
    try:
        async with db.begin_nested():
            distance = column.cosine_distance(list(vector))
            stmt = (
                select(Movie)
                .where(column.is_not(None), *conditions)
                .order_by(distance)
                .limit(k)
            )
            res = await db.execute(stmt)
            return list(res.scalars().all())
    except Exception:
        # Например, pgvector старой версии без HNSW. Вызывающий код
        # переключится на обычную выборку.
        return []


async def _popular_movies(db: AsyncSession, conditions: list, k: int) -> list[Movie]:
    popularity = (
        func.coalesce(Movie.kp_votes, 0) + func.coalesce(Movie.imdb_votes, 0)
    )
    try:
        async with db.begin_nested():
            stmt = (
                select(Movie)
                .where(*conditions)
                .order_by(popularity.desc(), Movie.id.asc())
                .limit(k)
            )
            res = await db.execute(stmt)
            return list(res.scalars().all())
    except Exception:
        return []


async def _retrieve_candidate_movies(
    db: AsyncSession,
    *,
    user_vecs: list[np.ndarray],
    vibe_vecs: list[np.ndarray],
    limit: int,
    exclude_ids: set[int] | None = None,
    restrict_ids: list[int] | None = None,
    min_kp: float | None = None,
    min_imdb: float | None = None,
    genre: str | None = None,
    country: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
) -> list[Movie]:
    """
    Достаёт компактный пул кандидатов через pgvector HNSW.

    - по вектору пользователя ищем похожие по item_embedding;
    - по вайб-запросу — по vibe_embedding;
    - если кандидатов мало (жёсткие фильтры, новый пользователь), добираем
      популярные фильмы, а в крайнем случае — все подходящие.
    """
    conditions = _movie_filter_conditions(
        min_kp=min_kp,
        min_imdb=min_imdb,
        genre=genre,
        country=country,
        year_from=year_from,
        year_to=year_to,
        exclude_ids=exclude_ids,
        restrict_ids=restrict_ids,
    )

    if restrict_ids is not None:
        res = await db.execute(select(Movie).where(*conditions))
        return list(res.scalars().all())

    k = min(ANN_MAX_CANDIDATES, max(limit * ANN_OVERFETCH, ANN_MIN_CANDIDATES))
    found: dict[int, Movie] = {}

    for vector in user_vecs:
        for movie in await _ann_movies(db, Movie.item_embedding, vector, conditions, k):
            found[movie.id] = movie
    for vector in vibe_vecs:
        for movie in await _ann_movies(db, Movie.vibe_embedding, vector, conditions, k):
            found[movie.id] = movie

    # ANN приблизительный: при жёстких фильтрах он может вернуть меньше
    # кандидатов, чем нужно. Тогда добираем популярное и, если совсем мало, всё.
    if len(found) < max(limit * 4, 40):
        for movie in await _popular_movies(db, conditions, k):
            found[movie.id] = movie

    if len(found) < max(limit, 1):
        try:
            async with db.begin_nested():
                res = await db.execute(select(Movie).where(*conditions))
                for movie in res.scalars().all():
                    found[movie.id] = movie
        except Exception:
            pass

    return list(found.values())


def _predict_user_vector(
    ratings: list[UserRating],
    movies_by_id: dict[int, Movie],
    user_id: int | None = None,
) -> np.ndarray | None:
    """Вычисляет 64d вектор вкуса пользователя через UserTower нейросети."""
    history = [
        r
        for r in ratings
        if r.status in ("watched", "watchlist") and r.movie_id in movies_by_id
    ]
    # Самые свежие оценки важнее старых, а не «первые попавшиеся из БД».
    history.sort(key=lambda r: (r.updated_at, r.id), reverse=True)
    if not history:
        return None

    model = _load_trained_model()
    if model is None:
        return None

    signature: tuple | None = None
    if user_id is not None:
        signature = _ratings_signature(ratings)
        cached = _USER_VEC_CACHE.get(user_id)
        if cached is not None and cached[0] == signature:
            return cached[1]

    device = get_compute_device()
    hist_embs, hist_sigs, hist_crits, hist_masks = [], [], [], []
    for r in history[:MAX_HISTORY]:
        m = movies_by_id[r.movie_id]
        if m.item_embedding is not None:
            emb = list(m.item_embedding)
        else:
            v, n, e, et = movie_to_tensors(m)
            with torch.no_grad():
                emb = (
                    model.encode_movie(
                        torch.tensor([v], dtype=torch.float32, device=device),
                        torch.tensor([n], dtype=torch.float32, device=device),
                        torch.tensor([e], dtype=torch.long, device=device),
                        torch.tensor([et], dtype=torch.long, device=device),
                    )[0]
                    .cpu()
                    .tolist()
                )
        sig, crit = preference_pair(r)
        hist_embs.append(emb)
        hist_sigs.append([sig])
        hist_crits.append(crit)
        hist_masks.append(1.0)

    while len(hist_embs) < MAX_HISTORY:
        hist_embs.append([0.0] * ITEM_EMB_DIM)
        hist_sigs.append([0.0])
        hist_crits.append([0.0] * NUM_CRITERIA)
        hist_masks.append(0.0)

    with torch.no_grad():
        u_vec = model.encode_user(
            torch.tensor([hist_embs], dtype=torch.float32, device=device),
            torch.tensor([hist_sigs], dtype=torch.float32, device=device),
            torch.tensor([hist_crits], dtype=torch.float32, device=device),
            torch.tensor([hist_masks], dtype=torch.float32, device=device),
        )[0]
    vector = u_vec.cpu().numpy()

    if user_id is not None and signature is not None:
        if len(_USER_VEC_CACHE) >= _USER_VEC_CACHE_MAX:
            _USER_VEC_CACHE.pop(next(iter(_USER_VEC_CACHE)))
        _USER_VEC_CACHE[user_id] = (signature, vector)

    return vector


def _vibe_match_threshold(
    movies: list[Movie],
    vibe_vec: np.ndarray | None,
) -> float:
    """Порог релевантности вайба относительно пула кандидатов.

    У HF-эмбеддингов косинус почти всегда высокий (0.7–0.9), поэтому
    фиксированный порог 0.25 пропускает всё. Берём верхнюю часть
    распределения: так в «точное попадание» идут действительно близкие
    по атмосфере фильмы, а остальные получают штраф.
    """
    if vibe_vec is None:
        return 0.25
    sims = [
        float(np.dot(vibe_vec, np.asarray(movie.vibe_embedding, dtype=np.float32)))
        for movie in movies
        if movie.vibe_embedding is not None
    ]
    if not sims:
        return 0.25
    return max(0.25, float(np.percentile(sims, 60)))


def _neural_score_for_movie(
    user_vec: np.ndarray | None,
    movie: Movie,
    neural_temperature: float,
) -> float:
    """Скор Two-Tower для одного фильма (0.5, если вектора ещё нет)."""
    if user_vec is None or movie.item_embedding is None:
        return 0.5
    item_vec = np.asarray(movie.item_embedding, dtype=np.float32)
    cos_sim = float(np.dot(user_vec, item_vec))
    temperature = max(0.5, min(20.0, float(neural_temperature)))
    return float(1.0 / (1.0 + np.exp(-temperature * cos_sim)))


def _personal_model_for_user(
    user_id: int,
    ratings: list[UserRating],
    movies_by_id: dict[int, Movie],
    user_vec: np.ndarray | None,
    weights: PersonWeights,
    neural_temperature: float,
) -> tuple[PersonalRanker | None, float]:
    """Обучает (или достаёт из кэша) персональный ранкер пользователя."""
    signature = _ratings_signature(ratings)
    cached = _PERSONAL_CACHE.get(user_id)
    if cached is not None and cached[0] == signature:
        return cached[1], cached[2]

    features: list[list[float]] = []
    labels: list[float] = []
    baseline_scores: list[float] = []
    for rating in ratings:
        if rating.status not in ("watched", "watchlist"):
            continue
        movie = movies_by_id.get(rating.movie_id)
        if movie is None:
            continue
        signal = preference_signal(rating)
        if abs(signal) < 0.05:
            continue
        neural = _neural_score_for_movie(user_vec, movie, neural_temperature)
        values = build_ranker_features(movie, neural, weights)
        baseline = predict_taste_score_from_features(values)
        if baseline is None:
            baseline = heuristic_taste_score(movie, neural, weights)
        features.append(values)
        labels.append(1.0 if signal > 0 else 0.0)
        baseline_scores.append(baseline)

    model = train_personal_ranker(
        features,
        labels,
        baseline_scores=baseline_scores,
    )
    weight = model.weight if model is not None and model.enabled else 0.0

    if len(_PERSONAL_CACHE) >= _PERSONAL_CACHE_MAX:
        _PERSONAL_CACHE.pop(next(iter(_PERSONAL_CACHE)))
    _PERSONAL_CACHE[user_id] = (signature, model, weight)
    return model, weight


def _score_movie_for_user(
    movie: Movie,
    user_vec: np.ndarray | None,
    vibe_query_vec: np.ndarray | None,
    weights: PersonWeights,
    query_stems: list[str] | None = None,
    active_concepts: list[int] | None = None,
    favorite_actors: set[str] | None = None,
    neural_temperature: float = 3.5,
    vibe_threshold: float = 0.25,
    personal_model: PersonalRanker | None = None,
    personal_weight: float = 0.0,
    use_ranker: bool = True,
) -> tuple[float, float, float, list[str], bool, int]:
    """
    Возвращает (итоговый_скор, vibe_similarity, neural_score, список_причин, vibe_matched, favorite_actor_hits).
    """
    reasons: list[str] = []

    # 0. Любимые актеры: небольшой бонус + приоритет при равном проценте совпадения
    favorite_hits = 0
    favorite_names: list[str] = []
    if favorite_actors:
        for actor in (movie.cast_members or [])[:8]:
            if normalize_ru(actor) in favorite_actors or person_key(actor) in favorite_actors:
                favorite_hits += 1
                favorite_names.append(actor)
    favorite_bonus = min(0.2, 0.08 * favorite_hits)
    for actor in reversed(favorite_names):
        reasons.insert(0, f"Любимый актёр: {actor}")

    # 0b. Страна производства: явный бонус/штраф к вкусу. Это не заменяет
    # нейросеть, но помогает, когда пользователь стабильно любит или не любит
    # кино определённых стран.
    country_bonus = 0.0
    country_names: list[str] = []
    for country_name in movie.countries or []:
        weight = weights.countries.get(country_name, 0.0)
        if weight > 0.4:
            country_bonus += 0.04
            country_names.append(country_name)
        elif weight < -0.6:
            country_bonus -= 0.06
    for country_name in reversed(country_names[:1]):
        reasons.insert(0, f"Любимая страна: {country_name}")

    # 1. Качественный базис (КП + IMDb) — нужен для причин и фоллбэка.
    ext_scores = [s for s in (movie.kp_rating, movie.imdb_rating) if s is not None]

    # 2. Нейросетевой скор (Two-Tower)
    neural_score = _neural_score_for_movie(user_vec, movie, neural_temperature)

    # 3. Вайб-сходство + проверка прямого попадания по концептам и стеммам
    vibe_sim = 0.0
    vibe_matched = vibe_query_vec is None
    if vibe_query_vec is not None and movie.vibe_embedding is not None:
        mv = np.asarray(movie.vibe_embedding, dtype=np.float32)
        vibe_sim = max(0.0, float(np.dot(vibe_query_vec, mv)))

        concept_hits = 0
        if active_concepts:
            concept_hits = sum(1 for idx in active_concepts if mv[idx] > 0.05)

        stem_hits = 0
        if query_stems:
            hay = normalize_ru(
                " ".join(
                    [movie.title_ru, movie.title_orig, movie.overview]
                    + list(movie.genres or [])
                    + list(movie.keywords or [])
                )
            )
            stem_hits = sum(1 for st in query_stems if st in hay)

        if concept_hits > 0 or stem_hits > 0 or vibe_sim >= vibe_threshold:
            vibe_matched = True
            reasons.append("Точное попадание в нужную атмосферу")

    if neural_score >= 0.68 and (vibe_query_vec is None or vibe_matched):
        reasons.append("Высокое совпадение с вашей нейросетью вкуса")

    # 4. Причины по графу персон и критериев. Сам скор считает ранкер
    # (или ручной блендинг, если ранкер ещё не обучен).
    for d in movie.directors or []:
        if weights.directors.get(person_key(d), 0.0) > 0.3:
            reasons.append(f"Режиссер {d}")
    for c in movie.cinematographers or []:
        if weights.cinematographers.get(person_key(c), 0.0) > 0.3:
            reasons.append(f"Оператор {c}")
    for a in (movie.cast_members or [])[:3]:
        if weights.actors.get(person_key(a), 0.0) > 0.25:
            reasons.append(f"В главной роли: {a}")
            break

    cp = movie.criteria_profile or {}
    for c_key, c_val in weights.criteria.items():
        if c_val > 0.4 and cp.get(c_key, 0.5) >= 0.8:
            label = CRITERIA_LABELS.get(c_key, c_key)
            reasons.append(f"Сильный аспект: {label}")

    # 5. Финальный вкусовой скор: обучаемый ранкер, а при его отсутствии —
    # прежний ручной блендинг. Любимые актёры остаются явным бонусом.
    values = build_ranker_features(movie, neural_score, weights)
    taste_score = (
        predict_taste_score_from_features(values) if use_ranker else None
    )
    if taste_score is None:
        taste_score = heuristic_taste_score(movie, neural_score, weights)

    # 6. Персональный ранкер пользователя. Чем больше у него пар
    # «понравилось/не понравилось», тем сильнее его голос против общего.
    if personal_model is not None and personal_weight > 0.0:
        personal_score = personal_model.score(values)
        taste_score = (
            (1.0 - personal_weight) * taste_score
            + personal_weight * personal_score
        )
        if personal_score >= 0.65:
            reasons.append("Совпадает с вашим личным вкусом")

    final_score = taste_score + favorite_bonus + country_bonus
    if vibe_query_vec is not None:
        # Вайб — не замена вкусу, а множитель релевантности.
        final_score *= 0.55 + 0.45 * vibe_sim
        if not vibe_matched:
            final_score *= 0.08

    # Не показываем совпадение больше 100%, даже если сумма бонусов это позволяет.
    final_score = max(0.0, min(1.0, final_score))

    if not reasons:
        if ext_scores and max(ext_scores) >= 8.0:
            reasons.append("Высокий рейтинг зрителей КП и IMDb")
        else:
            reasons.append("Хорошо расширяет ваш кинопрофиль")

    return (
        round(final_score, 4),
        round(vibe_sim, 4),
        round(neural_score, 4),
        reasons[:3],
        vibe_matched,
        favorite_hits,
    )


async def recommend_for_user(
    db: AsyncSession,
    user_id: int,
    vibe_query: str = "",
    min_kp: float | None = None,
    min_imdb: float | None = None,
    genre: str | None = None,
    country: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    limit: int = 15,
) -> list[RecommendationItemOut]:
    ratings_res = await db.execute(
        select(UserRating)
        .where(UserRating.user_id == user_id)
        .order_by(UserRating.updated_at.desc(), UserRating.id.desc())
    )
    user_ratings = list(ratings_res.scalars().all())

    # Для вектора вкуса и весов персон нужны только оценённые фильмы,
    # а не вся база.
    rated_movies = await _load_movies_by_ids(db, {r.movie_id for r in user_ratings})
    movies_by_id = {m.id: m for m in rated_movies}

    # Исключаем просмотренные (watched)
    watched_ids = {r.movie_id for r in user_ratings if r.status == "watched"}

    user_vec = _predict_user_vector(user_ratings, movies_by_id, user_id)
    neural_temperature = _model_temperature()
    weights = compute_person_weights(user_ratings, movies_by_id)
    personal_model, personal_weight = _personal_model_for_user(
        user_id,
        user_ratings,
        movies_by_id,
        user_vec,
        weights,
        neural_temperature,
    )
    favorite_by_user = await _load_favorite_actor_keys(db, [user_id])
    favorite_actors = favorite_by_user.get(user_id, set())

    vibe_vec = (
        np.asarray(encode_vibe_query(vibe_query), dtype=np.float32)
        if vibe_query.strip()
        else None
    )
    query_stems = extract_stems(vibe_query) if vibe_vec is not None else None
    # Концепты в первых 64 измерениях есть только у хэш-энкодера. У HF-вектора
    # координаты не соответствуют концептам, поэтому проверку отключаем.
    active_concepts = (
        [i for i in range(len(VIBE_CONCEPTS)) if vibe_vec[i] > 0.05]
        if vibe_vec is not None and not hf_vibe_active()
        else None
    )

    candidate_movies = await _retrieve_candidate_movies(
        db,
        user_vecs=[user_vec] if user_vec is not None else [],
        vibe_vecs=[vibe_vec] if vibe_vec is not None else [],
        limit=max(limit, 20),
        exclude_ids=watched_ids,
        min_kp=min_kp,
        min_imdb=min_imdb,
        genre=genre,
        country=country,
        year_from=year_from,
        year_to=year_to,
    )

    vibe_threshold = _vibe_match_threshold(candidate_movies, vibe_vec)

    matched_candidates: list[RecommendationItemOut] = []
    fallback_candidates: list[RecommendationItemOut] = []
    for m in candidate_movies:
        if "сериал" in (m.title_ru or "").lower():
            continue
        if m.id in watched_ids:
            continue
        if min_kp is not None and (m.kp_rating or 0.0) < min_kp:
            continue
        if min_imdb is not None and (m.imdb_rating or 0.0) < min_imdb:
            continue
        if genre and genre.strip() and genre.strip().lower() not in [g.lower() for g in (m.genres or [])]:
            continue
        if country and country.strip() and not movie_matches_country(m, country.strip()):
            continue
        if year_from is not None and m.release_year < year_from:
            continue
        if year_to is not None and m.release_year > year_to:
            continue

        score, v_sim, n_score, reasons, v_matched, fav_hits = _score_movie_for_user(
            movie=m,
            user_vec=user_vec,
            vibe_query_vec=vibe_vec,
            weights=weights,
            query_stems=query_stems,
            active_concepts=active_concepts,
            favorite_actors=favorite_actors,
            neural_temperature=neural_temperature,
            vibe_threshold=vibe_threshold,
            personal_model=personal_model,
            personal_weight=personal_weight,
        )
        rec = RecommendationItemOut(
            movie=MovieOut.model_validate(m),
            match_score=score,
            vibe_similarity=v_sim,
            neural_score=n_score,
            favorite_actor_hits=fav_hits,
            reasons=reasons,
        )
        if v_matched:
            matched_candidates.append(rec)
        else:
            fallback_candidates.append(rec)

    matched_candidates.sort(key=_rank_key, reverse=True)
    if len(matched_candidates) >= 3 or vibe_vec is None:
        return matched_candidates[:limit]
    fallback_candidates.sort(key=_rank_key, reverse=True)
    return (matched_candidates + fallback_candidates)[:limit]


async def recommend_for_team(
    db: AsyncSession,
    user_ids: list[int],
    vibe_query: str = "",
    allow_rewatch: bool = False,
    restrict_movie_ids: list[int] | None = None,
    limit: int = 10,
) -> list[dict]:
    """
    Групповой подбор по алгоритму Least Misery:
    TeamScore = 0.65 * mean(scores) + 0.35 * min(scores)
    Это гарантирует, что фильм не будет скучным никому в команде.
    """
    ratings_res = await db.execute(
        select(UserRating)
        .where(UserRating.user_id.in_(user_ids))
        .order_by(UserRating.updated_at.desc(), UserRating.id.desc())
    )
    all_ratings = list(ratings_res.scalars().all())

    ratings_by_user: dict[int, list[UserRating]] = defaultdict(list)
    watched_by_any: set[int] = set()
    disliked_by_any: set[int] = set()

    for r in all_ratings:
        ratings_by_user[r.user_id].append(r)
        if r.status == "watched":
            watched_by_any.add(r.movie_id)
            if r.quick_verdict == "dislike" or (r.score is not None and r.score < 6.0):
                disliked_by_any.add(r.movie_id)

    rated_movies = await _load_movies_by_ids(db, {r.movie_id for r in all_ratings})
    movies_by_id = {m.id: m for m in rated_movies}

    favorite_by_user = await _load_favorite_actor_keys(db, user_ids)
    neural_temperature = _model_temperature()

    user_profiles = {}
    for uid in user_ids:
        u_r = ratings_by_user[uid]
        u_vec = _predict_user_vector(u_r, movies_by_id, uid)
        u_weights = compute_person_weights(u_r, movies_by_id)
        personal_model, personal_weight = _personal_model_for_user(
            uid,
            u_r,
            movies_by_id,
            u_vec,
            u_weights,
            neural_temperature,
        )
        user_profiles[uid] = (
            u_vec,
            u_weights,
            favorite_by_user.get(uid, set()),
            personal_model,
            personal_weight,
        )

    vibe_vec = (
        np.asarray(encode_vibe_query(vibe_query), dtype=np.float32)
        if vibe_query.strip()
        else None
    )

    if restrict_movie_ids is not None:
        pool = await _retrieve_candidate_movies(
            db,
            user_vecs=[],
            vibe_vecs=[],
            limit=max(limit, 1),
            restrict_ids=list(dict.fromkeys(restrict_movie_ids)),
        )
    else:
        pool = await _retrieve_candidate_movies(
            db,
            user_vecs=[
                profile[0] for profile in user_profiles.values() if profile[0] is not None
            ],
            vibe_vecs=[vibe_vec] if vibe_vec is not None else [],
            limit=max(limit, 20),
            exclude_ids=set() if allow_rewatch else watched_by_any,
        )

    results = []
    vibe_threshold = _vibe_match_threshold(pool, vibe_vec)
    for m in pool:
        if "сериал" in (m.title_ru or "").lower():
            continue
        if restrict_movie_ids is None:
            if not allow_rewatch and m.id in watched_by_any:
                continue
            if allow_rewatch and m.id in disliked_by_any:
                continue

        per_user_scores = []
        merged_reasons: list[str] = []
        total_favorite_hits = 0
        for uid in user_ids:
            u_vec, weights, fav_set, personal_model, personal_weight = user_profiles[uid]
            sc, _, _, rs, _, fav_hits = _score_movie_for_user(
                movie=m,
                user_vec=u_vec,
                vibe_query_vec=vibe_vec,
                weights=weights,
                favorite_actors=fav_set,
                neural_temperature=neural_temperature,
                vibe_threshold=vibe_threshold,
                personal_model=personal_model,
                personal_weight=personal_weight,
            )
            per_user_scores.append(sc)
            total_favorite_hits += fav_hits
            merged_reasons.extend(rs)

        mean_sc = sum(per_user_scores) / len(per_user_scores)
        min_sc = min(per_user_scores)
        team_score = round(0.65 * mean_sc + 0.35 * min_sc, 4)

        # Уникальные причины
        unique_reasons = list(dict.fromkeys(merged_reasons))[:3]
        results.append(
            {
                "movie": m,
                "team_score": team_score,
                "min_user_score": round(min_sc, 4),
                "mean_user_score": round(mean_sc, 4),
                "favorite_actor_hits": total_favorite_hits,
                "reasons": unique_reasons,
            }
        )

    results.sort(
        key=lambda x: (
            round(x["team_score"] * 100),
            x["favorite_actor_hits"],
            x["team_score"],
        ),
        reverse=True,
    )
    return results[:limit]


async def build_taste_profile(db: AsyncSession, user_id: int) -> TasteProfileOut:
    movies_res = await db.execute(select(Movie))
    movies_by_id = {m.id: m for m in movies_res.scalars().all()}

    ratings_res = await db.execute(select(UserRating).where(UserRating.user_id == user_id))
    user_ratings = list(ratings_res.scalars().all())

    watched = [r for r in user_ratings if r.status == "watched"]
    watchlist = [r for r in user_ratings if r.status == "watchlist"]
    numeric_scores = [r.score for r in watched if r.score is not None]
    avg_score = round(sum(numeric_scores) / len(numeric_scores), 2) if numeric_scores else None

    weights = compute_person_weights(user_ratings, movies_by_id)

    # Веса персон хранятся по каноническим ключам — для профиля вкуса
    # подставляем самое читаемое встреченное написание.
    display_by_key: dict[str, str] = {}
    for movie in movies_by_id.values():
        for names in (movie.directors, movie.cinematographers, movie.cast_members):
            for raw in names or []:
                key = person_key(raw)
                if key:
                    display_by_key.setdefault(key, display_person_name(raw))

    def _top_items(
        weights: dict[str, float],
        label_map: dict[str, str] | None = None,
        display_map: dict[str, str] | None = None,
    ) -> list[TasteStatItem]:
        counts: Counter[str] = Counter()
        for r in watched:
            m = movies_by_id.get(r.movie_id)
            if not m:
                continue
            if label_map is not None:
                for ck in r.liked_criteria or []:
                    counts[ck] += 1
        items = [
            TasteStatItem(
                name=(
                    label_map.get(k, k)
                    if label_map
                    else (display_map or {}).get(k, k)
                ),
                weight=round(v, 2),
                count=counts.get(k, 1),
            )
            for k, v in weights.items()
            if v > 0
        ]
        items.sort(key=lambda x: x.weight, reverse=True)
        return items[:6]

    return TasteProfileOut(
        total_watched=len(watched),
        total_watchlist=len(watchlist),
        avg_score=avg_score,
        top_criteria=_top_items(weights.criteria, CRITERIA_LABELS),
        top_directors=_top_items(weights.directors, display_map=display_by_key),
        top_cinematographers=_top_items(weights.cinematographers, display_map=display_by_key),
        top_actors=_top_items(weights.actors, display_map=display_by_key),
        top_genres=_top_items(weights.genres),
        neural_model_ready=CHECKPOINT_PATH.exists(),
        device=get_device_label(),
    )
