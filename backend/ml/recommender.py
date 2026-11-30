from collections import Counter, defaultdict
from functools import lru_cache

import numpy as np
import torch
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FavoriteActor, Movie, UserRating
from app.people import display_person_name, person_key
from app.schemas import CRITERIA_LABELS, MovieOut, RecommendationItemOut, TasteProfileOut, TasteStatItem
from app.search_utils import extract_stems, normalize_ru
from ml.device import get_compute_device, get_device_label
from ml.models.two_tower import ITEM_EMB_DIM, NUM_CRITERIA, MovieTwoTowerNet
from ml.train_two_tower import CHECKPOINT_PATH, MAX_HISTORY, movie_to_tensors, rating_to_signal
from ml.vibe_encoder import VIBE_CONCEPTS, encode_vibe_text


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


def _compute_person_weights(
    ratings: list[UserRating],
    movies_by_id: dict[int, Movie],
) -> tuple[dict[str, float], dict[str, float], dict[str, float], dict[str, float], dict[str, float]]:
    """
    Строит граф предпочтений пользователя по:
    - режиссерам
    - операторам
    - актерам
    - жанрам
    - критериям оценки (setting, acting, directing, cinematography, ...)
    """
    directors: dict[str, float] = defaultdict(float)
    cinematographers: dict[str, float] = defaultdict(float)
    actors: dict[str, float] = defaultdict(float)
    genres: dict[str, float] = defaultdict(float)
    criteria_w: dict[str, float] = defaultdict(float)

    for r in ratings:
        if r.status != "watched":
            continue
        m = movies_by_id.get(r.movie_id)
        if not m:
            continue

        sig, _ = rating_to_signal(r)
        if abs(sig) < 0.05:
            sig = 0.2 if r.quick_verdict == "like" else (-0.2 if r.quick_verdict == "dislike" else 0.0)

        liked_c = set(r.liked_criteria or [])
        disliked_c = set(r.disliked_criteria or [])

        # Если пользователь отметил конкретный критерий — усиливаем соответствующие персоны!
        dir_boost = 1.8 if ({"directing", "atmosphere", "pacing"} & liked_c) else (-1.0 if "directing" in disliked_c else 1.0)
        cin_boost = 2.0 if ({"cinematography", "visual_style"} & liked_c) else (-1.0 if ({"cinematography", "visual_style"} & disliked_c) else 1.0)
        act_boost = 1.7 if ({"acting", "characters", "antagonist", "chemistry"} & liked_c) else (-1.0 if "acting" in disliked_c else 1.0)

        for d in m.directors or []:
            directors[person_key(d)] += sig * dir_boost
        for c in m.cinematographers or []:
            cinematographers[person_key(c)] += sig * cin_boost
        for a in (m.cast_members or [])[:3]:
            actors[person_key(a)] += sig * act_boost
        for g in m.genres or []:
            genres[g] += sig

        for c in liked_c:
            if c.startswith("actor:"):
                actors[person_key(c[6:])] += 1.5
            else:
                criteria_w[c] += max(0.5, sig + 0.5)
        for c in disliked_c:
            if c.startswith("actor:"):
                actors[person_key(c[6:])] -= 1.5
            else:
                criteria_w[c] -= 0.8

    return directors, cinematographers, actors, genres, criteria_w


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


def _checkpoint_token() -> int:
    try:
        return CHECKPOINT_PATH.stat().st_mtime_ns
    except OSError:
        return 0


def clear_user_vector_cache() -> None:
    _USER_VEC_CACHE.clear()


def _ratings_signature(ratings: list[UserRating]) -> tuple:
    """Подпись истории: меняется при любой правке оценки или переобучении."""
    watched = [r for r in ratings if r.status == "watched"]
    watched.sort(key=lambda r: (r.updated_at, r.id), reverse=True)
    return (
        _checkpoint_token(),
        tuple(
            (
                r.movie_id,
                r.updated_at.isoformat() if r.updated_at else "",
                r.score,
                r.quick_verdict,
                tuple(r.liked_criteria or []),
                tuple(r.disliked_criteria or []),
            )
            for r in watched[:MAX_HISTORY]
        ),
    )


def _movie_filter_conditions(
    *,
    min_kp: float | None = None,
    min_imdb: float | None = None,
    genre: str | None = None,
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
    watched = [
        r
        for r in ratings
        if r.status == "watched" and r.movie_id in movies_by_id
    ]
    # Самые свежие оценки важнее старых, а не «первые попавшиеся из БД».
    watched.sort(key=lambda r: (r.updated_at, r.id), reverse=True)
    if not watched:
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
    for r in watched[:MAX_HISTORY]:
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
        sig, crit = rating_to_signal(r)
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


def _score_movie_for_user(
    movie: Movie,
    user_vec: np.ndarray | None,
    vibe_query_vec: np.ndarray | None,
    directors_w: dict[str, float],
    cinematographers_w: dict[str, float],
    actors_w: dict[str, float],
    genres_w: dict[str, float],
    criteria_w: dict[str, float],
    query_stems: list[str] | None = None,
    active_concepts: list[int] | None = None,
    favorite_actors: set[str] | None = None,
    neural_temperature: float = 3.5,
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

    # 1. Качественный базис (КП + IMDb)
    ext_scores = [s for s in (movie.kp_rating, movie.imdb_rating) if s is not None]
    quality = (sum(ext_scores) / len(ext_scores) / 10.0) if ext_scores else 0.7

    # 2. Нейросетевой скор (Two-Tower)
    neural_score = 0.5
    if user_vec is not None and movie.item_embedding is not None:
        item_vec = np.asarray(movie.item_embedding, dtype=np.float32)
        cos_sim = float(np.dot(user_vec, item_vec))
        # Температура из обученной модели, а не жёстко зашитое 3.5.
        temperature = max(0.5, min(20.0, float(neural_temperature)))
        neural_score = float(1.0 / (1.0 + np.exp(-temperature * cos_sim)))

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

        if concept_hits > 0 or stem_hits > 0 or vibe_sim >= 0.25:
            vibe_matched = True
            reasons.append("Точное попадание в нужную атмосферу")

    if neural_score >= 0.68 and (vibe_query_vec is None or vibe_matched):
        reasons.append("Высокое совпадение с вашей нейросетью вкуса")

    # 4. Граф персон и критериев
    person_bonus = 0.0
    for d in movie.directors or []:
        if directors_w.get(person_key(d), 0.0) > 0.3:
            person_bonus += 0.16
            reasons.append(f"Режиссер {d}")
    for c in movie.cinematographers or []:
        if cinematographers_w.get(person_key(c), 0.0) > 0.3:
            person_bonus += 0.14
            reasons.append(f"Оператор {c}")
    for a in (movie.cast_members or [])[:3]:
        aw = actors_w.get(person_key(a), 0.0)
        if aw > 0.25:
            person_bonus += 0.14
            reasons.append(f"В главной роли: {a}")
            break
        elif aw < -0.4:
            person_bonus -= 0.18

    genre_bonus = 0.0
    for g in movie.genres or []:
        gw = genres_w.get(g, 0.0)
        if gw > 0.3:
            genre_bonus += 0.04
        elif gw < -0.5:
            genre_bonus -= 0.08

    # Критериальный бонус
    crit_bonus = 0.0
    cp = movie.criteria_profile or {}
    for c_key, c_val in criteria_w.items():
        if c_val > 0.4 and cp.get(c_key, 0.5) >= 0.8:
            crit_bonus += 0.05
            label = CRITERIA_LABELS.get(c_key, c_key)
            reasons.append(f"Сильный аспект: {label}")

    if vibe_query_vec is not None:
        final_score = (
            0.58 * vibe_sim
            + 0.22 * neural_score
            + 0.12 * quality
            + min(0.18, person_bonus + genre_bonus + crit_bonus)
            + favorite_bonus
        )
        if not vibe_matched:
            final_score *= 0.08
    else:
        final_score = (
            0.42 * neural_score
            + 0.28 * quality
            + min(0.35, person_bonus + genre_bonus + crit_bonus)
            + favorite_bonus
        )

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
    directors_w, cinematographers_w, actors_w, genres_w, criteria_w = _compute_person_weights(
        user_ratings, movies_by_id
    )
    favorite_by_user = await _load_favorite_actor_keys(db, [user_id])
    favorite_actors = favorite_by_user.get(user_id, set())

    vibe_vec = (
        np.asarray(encode_vibe_text(vibe_query), dtype=np.float32)
        if vibe_query.strip()
        else None
    )
    query_stems = extract_stems(vibe_query) if vibe_vec is not None else None
    active_concepts = (
        [i for i in range(len(VIBE_CONCEPTS)) if vibe_vec[i] > 0.05]
        if vibe_vec is not None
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
        year_from=year_from,
        year_to=year_to,
    )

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
        if year_from is not None and m.release_year < year_from:
            continue
        if year_to is not None and m.release_year > year_to:
            continue

        score, v_sim, n_score, reasons, v_matched, fav_hits = _score_movie_for_user(
            movie=m,
            user_vec=user_vec,
            vibe_query_vec=vibe_vec,
            directors_w=directors_w,
            cinematographers_w=cinematographers_w,
            actors_w=actors_w,
            genres_w=genres_w,
            criteria_w=criteria_w,
            query_stems=query_stems,
            active_concepts=active_concepts,
            favorite_actors=favorite_actors,
            neural_temperature=neural_temperature,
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
        user_profiles[uid] = (
            _predict_user_vector(u_r, movies_by_id, uid),
            *_compute_person_weights(u_r, movies_by_id),
            favorite_by_user.get(uid, set()),
        )

    vibe_vec = (
        np.asarray(encode_vibe_text(vibe_query), dtype=np.float32)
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
            u_vec, d_w, c_w, a_w, g_w, cr_w, fav_set = user_profiles[uid]
            sc, _, _, rs, _, fav_hits = _score_movie_for_user(
                movie=m,
                user_vec=u_vec,
                vibe_query_vec=vibe_vec,
                directors_w=d_w,
                cinematographers_w=c_w,
                actors_w=a_w,
                genres_w=g_w,
                criteria_w=cr_w,
                favorite_actors=fav_set,
                neural_temperature=neural_temperature,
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

    d_w, c_w, a_w, g_w, cr_w = _compute_person_weights(user_ratings, movies_by_id)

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
        top_criteria=_top_items(cr_w, CRITERIA_LABELS),
        top_directors=_top_items(d_w, display_map=display_by_key),
        top_cinematographers=_top_items(c_w, display_map=display_by_key),
        top_actors=_top_items(a_w, display_map=display_by_key),
        top_genres=_top_items(g_w),
        neural_model_ready=CHECKPOINT_PATH.exists(),
        device=get_device_label(),
    )
