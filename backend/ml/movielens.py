"""
Загрузка и подготовка MovieLens для предобучения Two-Tower.

MovieLens даёт десятки тысяч реальных оценок, которых не хватает нашей
базе. Мы не тянем чужие фильмы: находим фильмы датасета в нашей базе по
названию и году и строим из оценок «псевдопользователей» те же эпизоды
(история + цель), что использует основной скрипт обучения.

Датасет не коммитится и скачивается в backend/data/raw/movielens/.
"""

from __future__ import annotations

import csv
import io
import random
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.models import Movie
from app.search_utils import normalize_ru
from ml.models.two_tower import NUM_CRITERIA

MOVIELENS_VERSION = "ml-latest-small"
MOVIELENS_URL = (
    f"https://files.grouplens.org/datasets/movielens/{MOVIELENS_VERSION}.zip"
)
MOVIELENS_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "movielens"

# Артикли в разных языках: «The Matrix» и «Matrix, The» — один фильм.
_ARTICLES = {
    "the", "a", "an",
    "il", "lo", "la", "le", "les", "los", "las",
    "der", "die", "das", "el",
}
_YEAR_RE = re.compile(r"\((\d{4})\)\s*$")
_TRAILING_ARTICLE_RE = re.compile(r",\s*(the|a|an)\s*$", re.IGNORECASE)


@dataclass
class MovieLensDataset:
    """Сопоставление movieId -> ключ фильма и все оценки датасета."""

    key_by_movie_id: dict[int, tuple[str, int | None]]
    ratings: list[tuple[int, int, float, int]]  # userId, movieId, rating, timestamp


def ensure_dataset(root: Path | None = None) -> Path:
    """Возвращает папку датасета, скачивая и распаковывая его при необходимости."""
    base = root or MOVIELENS_DIR
    target = base / MOVIELENS_VERSION
    if (target / "movies.csv").exists() and (target / "ratings.csv").exists():
        return target

    base.mkdir(parents=True, exist_ok=True)
    response = httpx.get(MOVIELENS_URL, timeout=180, follow_redirects=True)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        archive.extractall(base)
    return target


def split_title_year(title: str) -> tuple[str, int | None]:
    """Отделяет год в конце названия: «Toy Story (1995)» -> («Toy Story», 1995)."""
    cleaned = (title or "").strip()
    match = _YEAR_RE.search(cleaned)
    if not match:
        return cleaned, None
    return cleaned[: match.start()].strip(), int(match.group(1))


def title_key(title: str, year: int | None = None) -> tuple[str, int | None]:
    """Нормализованный ключ фильма: без артиклей, пунктуации и порядка «, The»."""
    title_part, parsed_year = split_title_year(title)
    if parsed_year is not None:
        year = parsed_year

    cleaned = title_part.replace("&", " and ")
    cleaned = _TRAILING_ARTICLE_RE.sub("", cleaned)
    normalized = normalize_ru(cleaned)
    words = [word for word in normalized.split() if word not in _ARTICLES]
    return " ".join(words), year


def load_dataset(root: Path | None = None) -> MovieLensDataset:
    """Читает movies.csv и ratings.csv MovieLens."""
    folder = ensure_dataset(root)

    key_by_movie_id: dict[int, tuple[str, int | None]] = {}
    with open(folder / "movies.csv", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            movie_id = int(row["movieId"])
            key_by_movie_id[movie_id] = title_key(row["title"])

    ratings: list[tuple[int, int, float, int]] = []
    with open(folder / "ratings.csv", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            ratings.append(
                (
                    int(row["userId"]),
                    int(row["movieId"]),
                    float(row["rating"]),
                    int(row["timestamp"]),
                )
            )

    return MovieLensDataset(key_by_movie_id=key_by_movie_id, ratings=ratings)


def build_title_index(movies: list[Movie]) -> dict[tuple[str, int | None], Movie]:
    """Индекс фильмов базы по ключу. Неоднозначные ключи пропускаем."""
    buckets: dict[tuple[str, int | None], list[Movie]] = defaultdict(list)
    for movie in movies:
        seen_keys: set[tuple[str, int | None]] = set()
        for title in (movie.title_orig, movie.title_ru):
            if not title:
                continue
            key = title_key(title, movie.release_year)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            buckets[key].append(movie)
    return {key: items[0] for key, items in buckets.items() if len(items) == 1}


def movielens_signal(rating: float) -> float:
    """Оценка MovieLens 0.5–5 -> сигнал [-1, 1] вокруг нейтральной тройки."""
    return float(max(-1.0, min(1.0, (rating - 3.0) / 2.0)))


def build_pretrain_samples(
    movies: list[Movie],
    dataset: MovieLensDataset,
    *,
    max_history: int = 16,
    min_user_ratings: int = 3,
    neutral_band: float = 0.25,
    max_samples: int = 20000,
    val_fraction: float = 0.15,
    seed: int = 42,
) -> tuple[list[dict], dict[int, tuple[list[tuple[Movie, float, list[float]]], list[tuple[Movie, float]]]], dict]:
    """
    Строит эпизоды для предобучения и отложенную валидацию из MovieLens.

    Для каждой сильной оценки (нравится/не нравится) берём остальные
    оценки пользователя как историю. Нейтральные оценки (около 3) целями
    не становятся, но в историю попадают. Самые поздние оценки каждого
    пользователя уходят в валидацию — как в реальном time-based split.
    """
    index = build_title_index(movies)
    ratings_by_user: dict[int, list[tuple[int, float, Movie]]] = defaultdict(list)

    matched_ratings = 0
    matched_movie_ids: set[int] = set()
    for user_id, movie_id, rating, timestamp in dataset.ratings:
        key = dataset.key_by_movie_id.get(movie_id)
        movie = index.get(key) if key is not None else None
        if movie is None:
            continue
        ratings_by_user[user_id].append((timestamp, rating, movie))
        matched_ratings += 1
        matched_movie_ids.add(movie.id)

    samples: list[dict] = []
    val_groups: dict[
        int,
        tuple[list[tuple[Movie, float, list[float]]], list[tuple[Movie, float]]],
    ] = {}
    users_used = 0
    positives = 0
    negatives = 0
    val_targets = 0
    neutral_criteria = [0.0] * NUM_CRITERIA

    for user_id, entries in ratings_by_user.items():
        if len(entries) < min_user_ratings:
            continue
        entries.sort(key=lambda item: item[0])
        users_used += 1

        n_val = 0
        if val_fraction > 0 and len(entries) >= 5:
            n_val = max(1, int(round(len(entries) * val_fraction)))
        train_entries = entries[:-n_val] if n_val else entries
        holdout_entries = entries[-n_val:] if n_val else []

        history_pairs = [
            (movie, movielens_signal(rating), neutral_criteria)
            for _, rating, movie in train_entries
        ][-max_history:]

        if holdout_entries and history_pairs:
            targets = []
            for _, rating, movie in holdout_entries:
                signal = movielens_signal(rating)
                if abs(signal) < neutral_band:
                    continue
                targets.append((movie, (signal + 1.0) / 2.0))
            if targets:
                val_groups[user_id] = (history_pairs, targets)
                val_targets += len(targets)

        for idx, (_, rating, target_movie) in enumerate(train_entries):
            signal = movielens_signal(rating)
            if abs(signal) < neutral_band:
                continue

            history = [
                (movie, movielens_signal(other_rating), neutral_criteria)
                for j, (_, other_rating, movie) in enumerate(train_entries)
                if j != idx
            ][-max_history:]
            if not history:
                continue

            samples.append(
                {
                    "hist": history,
                    "target": target_movie,
                    "label": (signal + 1.0) / 2.0,
                    "source": "movielens",
                }
            )
            if signal > 0:
                positives += 1
            else:
                negatives += 1

    if len(samples) > max_samples:
        rng = random.Random(seed)
        samples = rng.sample(samples, max_samples)
        rng.shuffle(samples)

    stats = {
        "matched_movies": len(matched_movie_ids),
        "title_keys": len(index),
        "matched_ratings": matched_ratings,
        "users_used": users_used,
        "samples": len(samples),
        "positives": positives,
        "negatives": negatives,
        "val_users": len(val_groups),
        "val_targets": val_targets,
    }
    return samples, val_groups, stats
