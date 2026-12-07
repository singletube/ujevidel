"""
Общие признаки для рекомендаций: сигнал оценки, веса персон и эвристики.

Модуль намеренно не зависит от `ml.recommender` / `ml.train_two_tower`,
чтобы его могли использовать и обучение ранкера, и инференс без циклов импорта.
"""

import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.models import Movie, UserRating
from app.people import person_key
from ml.models.two_tower import CRITERIA_ORDER


@dataclass
class PersonWeights:
    """Накопленные предпочтения пользователя по персонам, жанрам и критериям."""

    directors: dict[str, float] = field(default_factory=dict)
    cinematographers: dict[str, float] = field(default_factory=dict)
    actors: dict[str, float] = field(default_factory=dict)
    genres: dict[str, float] = field(default_factory=dict)
    countries: dict[str, float] = field(default_factory=dict)
    criteria: dict[str, float] = field(default_factory=dict)


def rating_to_signal(rating: UserRating) -> tuple[float, list[float]]:
    """Переводит оценку пользователя и теги критериев в сигнал для UserTower."""
    if rating.score is not None:
        sig = (rating.score - 5.5) / 4.5  # [-1, 1]
    elif rating.quick_verdict == "like":
        sig = 0.65
    elif rating.quick_verdict == "dislike":
        sig = -0.65
    else:
        sig = 0.0

    liked = set(rating.liked_criteria or [])
    disliked = set(rating.disliked_criteria or [])
    crit_vec = []
    for c in CRITERIA_ORDER:
        if c in liked:
            crit_vec.append(1.0)
        elif c in disliked:
            crit_vec.append(-1.0)
        else:
            crit_vec.append(0.0)

    # Теги конкретных актеров (actor:<Имя>) не входят в CRITERIA_ORDER,
    # поэтому учитываем их через ближайшие аспекты — «Актерская игра» и «Характеры».
    # Так выбор любимого актера реально влияет на вектор вкуса нейросети.
    actor_liked = any(c.startswith("actor:") for c in liked)
    actor_disliked = any(c.startswith("actor:") for c in disliked)
    if actor_liked or actor_disliked:
        sign = 1.0 if actor_liked else -1.0
        for key in ("acting", "characters"):
            idx = CRITERIA_ORDER.index(key)
            if crit_vec[idx] == 0.0:
                crit_vec[idx] = sign
    return float(max(-1.0, min(1.0, sig))), crit_vec


def soft_label(signal: float) -> float:
    """Переводит сигнал [-1, 1] в мягкую цель [0, 1] вместо жёсткого 0/1."""
    return float(max(0.0, min(1.0, (signal + 1.0) / 2.0)))


# «Буду смотреть» — слабый положительный сигнал: пользователь ещё не оценил
# фильм, но явно им заинтересовался. «Не смотрел» предпочтений не несёт.
WATCHLIST_SIGNAL = 0.18


def preference_signal(rating: UserRating) -> float:
    """Сигнал предпочтения: watched — сильный, watchlist — слабый, иначе 0."""
    if rating.status == "watchlist":
        return WATCHLIST_SIGNAL
    if rating.status != "watched":
        return 0.0

    sig, _ = rating_to_signal(rating)
    if abs(sig) < 0.05:
        if rating.quick_verdict == "like":
            sig = 0.2
        elif rating.quick_verdict == "dislike":
            sig = -0.2
        else:
            sig = 0.0
    return sig


def preference_pair(rating: UserRating) -> tuple[float, list[float]]:
    """Сигнал и вектор критериев для UserTower с учётом слабых статусов."""
    sig = preference_signal(rating)
    if rating.status == "watched":
        _, crit = rating_to_signal(rating)
    else:
        crit = [0.0] * len(CRITERIA_ORDER)
    return sig, crit


def clip01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def _criteria_sets(signals: dict[str, float]) -> tuple[set[str], set[str]]:
    liked = {key for key, value in signals.items() if value >= 0.5}
    disliked = {key for key, value in signals.items() if value <= -0.5}
    return liked, disliked


def _person_weights_from_events(
    events: Iterable[tuple[Movie, float, set[str], set[str]]],
) -> PersonWeights:
    directors: dict[str, float] = defaultdict(float)
    cinematographers: dict[str, float] = defaultdict(float)
    actors: dict[str, float] = defaultdict(float)
    genres: dict[str, float] = defaultdict(float)
    countries: dict[str, float] = defaultdict(float)
    criteria: dict[str, float] = defaultdict(float)

    for movie, sig, liked_c, disliked_c in events:
        # Если пользователь отметил конкретный критерий — усиливаем персон.
        dir_boost = (
            1.8
            if ({"directing", "atmosphere", "pacing"} & liked_c)
            else (-1.0 if "directing" in disliked_c else 1.0)
        )
        cin_boost = (
            2.0
            if ({"cinematography", "visual_style"} & liked_c)
            else (-1.0 if ({"cinematography", "visual_style"} & disliked_c) else 1.0)
        )
        act_boost = (
            1.7
            if ({"acting", "characters", "antagonist", "chemistry"} & liked_c)
            else (-1.0 if "acting" in disliked_c else 1.0)
        )

        for d in movie.directors or []:
            directors[person_key(d)] += sig * dir_boost
        for c in movie.cinematographers or []:
            cinematographers[person_key(c)] += sig * cin_boost
        for a in (movie.cast_members or [])[:3]:
            actors[person_key(a)] += sig * act_boost
        for g in movie.genres or []:
            genres[g] += sig
        # Страна производства — устойчивый вкусовой сигнал: советское кино,
        # американские блокбастеры и корейские триллеры нравятся разной аудитории.
        for c in movie.countries or []:
            countries[c] += sig

        for c in liked_c:
            if c.startswith("actor:"):
                actors[person_key(c[6:])] += 1.5
            else:
                criteria[c] += max(0.5, sig + 0.5)
        for c in disliked_c:
            if c.startswith("actor:"):
                actors[person_key(c[6:])] -= 1.5
            else:
                criteria[c] -= 0.8

    return PersonWeights(
        directors=dict(directors),
        cinematographers=dict(cinematographers),
        actors=dict(actors),
        genres=dict(genres),
        countries=dict(countries),
        criteria=dict(criteria),
    )


def compute_person_weights(
    ratings: list[UserRating],
    movies_by_id: dict[int, Movie],
) -> PersonWeights:
    """Строит предпочтения пользователя по оценкам из БД."""
    events: list[tuple[Movie, float, set[str], set[str]]] = []
    for rating in ratings:
        # «Не смотрел» не несёт предпочтения, «буду смотреть» — слабый плюс.
        if rating.status not in ("watched", "watchlist"):
            continue
        movie = movies_by_id.get(rating.movie_id)
        if movie is None:
            continue

        sig = preference_signal(rating)
        liked = set(rating.liked_criteria or [])
        disliked = set(rating.disliked_criteria or [])
        events.append((movie, sig, liked, disliked))

    return _person_weights_from_events(events)


def compute_person_weights_from_pairs(
    history: Iterable[tuple[Movie, float, list[float]]],
) -> PersonWeights:
    """То же, но по готовым (фильм, сигнал, вектор критериев) — для обучения."""
    events: list[tuple[Movie, float, set[str], set[str]]] = []
    for movie, sig, crit in history:
        liked, disliked = _criteria_sets(dict(zip(CRITERIA_ORDER, crit)))
        events.append((movie, sig, liked, disliked))
    return _person_weights_from_events(events)


def movie_quality(movie: Movie) -> float:
    ext_scores = [s for s in (movie.kp_rating, movie.imdb_rating) if s is not None]
    return (sum(ext_scores) / len(ext_scores) / 10.0) if ext_scores else 0.7


def heuristic_taste_score(
    movie: Movie,
    neural_score: float,
    weights: PersonWeights,
) -> float:
    """
    Старый ручной блендинг без вайб-запроса.

    Оставлен как фоллбэк, если ранкер ещё не обучен/не загрузился, и как
    baseline для выбора лучшей модели на валидации.
    """
    person_bonus = 0.0
    for d in movie.directors or []:
        if weights.directors.get(person_key(d), 0.0) > 0.3:
            person_bonus += 0.16
    for c in movie.cinematographers or []:
        if weights.cinematographers.get(person_key(c), 0.0) > 0.3:
            person_bonus += 0.14
    for a in (movie.cast_members or [])[:3]:
        aw = weights.actors.get(person_key(a), 0.0)
        if aw > 0.25:
            person_bonus += 0.14
            break
        if aw < -0.4:
            person_bonus -= 0.18

    genre_bonus = 0.0
    for g in movie.genres or []:
        gw = weights.genres.get(g, 0.0)
        if gw > 0.3:
            genre_bonus += 0.04
        elif gw < -0.5:
            genre_bonus -= 0.08

    country_bonus = 0.0
    for c in movie.countries or []:
        cw = weights.countries.get(c, 0.0)
        if cw > 0.4:
            country_bonus += 0.04
        elif cw < -0.6:
            country_bonus -= 0.06

    crit_bonus = 0.0
    profile = movie.criteria_profile or {}
    for key, value in weights.criteria.items():
        if value > 0.4 and profile.get(key, 0.5) >= 0.8:
            crit_bonus += 0.05

    score = 0.42 * neural_score + 0.28 * movie_quality(movie) + min(
        0.35, person_bonus + genre_bonus + country_bonus + crit_bonus
    )
    return clip01(score)


def popularity_log_norm(votes: int | None) -> float:
    return clip01(math.log1p(votes or 0) / 15.0)
