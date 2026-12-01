"""
Пересчитывает vibe_embedding всех фильмов текущим энкодером.

Запуск из папки backend/:
    python -m scripts.recompute_vibe

Нужно после включения HF-модели (`USE_HF_VIBE_MODEL=true`), потому что
векторы фильмов и поисковых запросов должны быть получены одной моделью.
"""

import asyncio

from sqlalchemy import select

from app.database import AsyncSessionLocal, init_db
from app.models import Movie
from ml.vibe_encoder import encode_vibe_texts, hf_vibe_active

BATCH_SIZE = 128


def movie_vibe_text(movie: Movie) -> str:
    """Текст фильма для эмбеддинга: название, сюжет, жанры и ключевые слова."""
    return " ".join(
        [
            movie.title_ru or "",
            movie.title_orig or "",
            movie.overview or "",
            *list(movie.genres or []),
            *list(movie.keywords or []),
        ]
    ).strip()


async def main() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        movies = list((await db.execute(select(Movie))).scalars().all())
        total = len(movies)
        if not total:
            print("В базе нет фильмов")
            return

        for start in range(0, total, BATCH_SIZE):
            chunk = movies[start : start + BATCH_SIZE]
            vectors = encode_vibe_texts([movie_vibe_text(m) for m in chunk])
            for movie, vector in zip(chunk, vectors):
                movie.vibe_embedding = vector
            await db.commit()
            print(f"{min(start + BATCH_SIZE, total)}/{total}")

        print(
            f"Готово: обновлено {total} фильмов, "
            f"энкодер={'HF' if hf_vibe_active() else 'hash-fallback'}"
        )


if __name__ == "__main__":
    asyncio.run(main())
