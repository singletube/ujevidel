"""
Обучаемый ранкер финальной выдачи.

Две башни предсказывают «насколько фильм похож на вкус», но финальный скор
раньше собирался вручную из нейросети, качества, персон и жанров. Здесь та же
информация подаётся в небольшую MLP, которая учится на реальных оценках
пользователей и заменяет ручные коэффициенты.

Вайб-запрос и бонус за любимых актёров остаются снаружи ранкера: вайб — это
отдельный фильтр релевантности, а любимые актёры — явное предпочтение,
которое не должно «размываться» обучением.
"""

from functools import lru_cache
from pathlib import Path

import torch
import torch.nn as nn

from app.models import Movie
from app.people import person_key
from ml.device import get_compute_device
from ml.features import (
    PersonWeights,
    clip01,
    movie_quality,
    popularity_log_norm,
)

CHECKPOINT_DIR = Path(__file__).resolve().parent / "checkpoints"
RANKER_CHECKPOINT = CHECKPOINT_DIR / "ranker.pt"

# Порядок фиксирован: он сохраняется в checkpoint и проверяется при загрузке.
RANKER_FEATURES = (
    "neural_score",
    "quality",
    "popularity",
    "year_norm",
    "runtime_norm",
    "director_hit",
    "cinematographer_hit",
    "actor_hit",
    "actor_negative",
    "genre_pos",
    "genre_neg",
    "criteria_hit",
)
NUM_RANKER_FEATURES = len(RANKER_FEATURES)


def build_ranker_features(
    movie: Movie,
    neural_score: float,
    weights: PersonWeights,
) -> list[float]:
    """Строит ограниченные признаки [0, 1] для ранкера.

    Все значения клиппятся, чтобы выбросы в данных (очень длинный фильм,
    редкий жанр, десятки любимых персон) не ломали обучение.
    """
    director_hit = 1.0 if any(
        weights.directors.get(person_key(d), 0.0) > 0.3
        for d in (movie.directors or [])
    ) else 0.0
    cinematographer_hit = 1.0 if any(
        weights.cinematographers.get(person_key(c), 0.0) > 0.3
        for c in (movie.cinematographers or [])
    ) else 0.0

    actor_positive = 0
    actor_negative = 0.0
    for actor in (movie.cast_members or [])[:3]:
        actor_weight = weights.actors.get(person_key(actor), 0.0)
        if actor_weight > 0.25:
            actor_positive += 1
        elif actor_weight < -0.4:
            actor_negative = 1.0

    genre_pos = 0
    genre_neg = 0
    for genre in movie.genres or []:
        genre_weight = weights.genres.get(genre, 0.0)
        if genre_weight > 0.3:
            genre_pos += 1
        elif genre_weight < -0.5:
            genre_neg += 1

    profile = movie.criteria_profile or {}
    criteria_hit = sum(
        1
        for key, value in weights.criteria.items()
        if value > 0.4 and profile.get(key, 0.5) >= 0.8
    )

    return [
        clip01(neural_score),
        clip01(movie_quality(movie)),
        popularity_log_norm((movie.kp_votes or 0) + (movie.imdb_votes or 0)),
        clip01(((movie.release_year or 2000) - 1960) / 70.0),
        clip01(((movie.runtime_minutes or 110) - 60) / 140.0),
        director_hit,
        cinematographer_hit,
        clip01(actor_positive / 3.0),
        actor_negative,
        clip01(genre_pos / 3.0),
        clip01(genre_neg / 3.0),
        clip01(criteria_hit / 3.0),
    ]


class RankerNet(nn.Module):
    """Небольшая MLP: признаки -> вероятность, что фильм понравится."""

    def __init__(self, in_dim: int = NUM_RANKER_FEATURES, hidden: int = 48) -> None:
        super().__init__()
        self.net = nn.Sequential(
            # LayerNorm на входе убирает разницу масштабов признаков и
            # делает модель устойчивой к выбросам.
            nn.LayerNorm(in_dim),
            nn.Linear(in_dim, hidden),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(hidden, hidden),
            nn.GELU(),
            nn.Linear(hidden, 1),
        )

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return self.net(features).squeeze(-1)


@lru_cache(maxsize=1)
def _load_ranker() -> tuple[RankerNet, tuple[str, ...]] | None:
    """Загружает обученный ранкер. None, если его нет или он отключён."""
    if not RANKER_CHECKPOINT.exists():
        return None
    try:
        device = get_compute_device()
        payload = torch.load(RANKER_CHECKPOINT, map_location=device, weights_only=True)
        if not isinstance(payload, dict) or not payload.get("enabled", True):
            return None
        features = tuple(payload.get("features") or RANKER_FEATURES)
        model = RankerNet(in_dim=len(features)).to(device)
        model.load_state_dict(payload["state_dict"])
        model.eval()
        return model, features
    except Exception:
        return None


def clear_ranker_cache() -> None:
    _load_ranker.cache_clear()


def ranker_available() -> bool:
    return _load_ranker() is not None


def predict_taste_score_from_features(values: list[float]) -> float | None:
    """Вероятность «зайдёт» по уже собранным признакам ранкера."""
    loaded = _load_ranker()
    if loaded is None:
        return None

    model, features = loaded
    by_name = dict(zip(RANKER_FEATURES, values))
    row = [by_name.get(name, 0.0) for name in features]
    device = next(model.parameters()).device
    with torch.no_grad():
        logits = model(torch.tensor([row], dtype=torch.float32, device=device))
    return float(torch.sigmoid(logits).item())


def predict_taste_score(
    movie: Movie,
    neural_score: float,
    weights: PersonWeights,
) -> float | None:
    """Возвращает вероятность «зайдёт» [0, 1] или None, если ранкера нет."""
    values = build_ranker_features(movie, neural_score, weights)
    return predict_taste_score_from_features(values)
