"""
Скрипт обогащения фильмов русскими названиями, описаниями, постерами,
операторами (TMDB API) и оценками с Кинопоиска (Kinopoisk Unofficial API).

Ключи задаются в .env:
    TMDB_API_KEY=...
    KINOPOISK_API_KEY=...

Запуск из backend/:
    python -m scripts.enrich_tmdb_kp --limit 200
"""

import argparse
import asyncio
import httpx
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal, init_db
from app.models import Movie
from ml.vibe_encoder import encode_vibe_text


async def enrich_batch(limit: int) -> None:
    await init_db()
    if not settings.tmdb_api_key and not settings.kinopoisk_api_key:
        print("В .env не указаны TMDB_API_KEY или KINOPOISK_API_KEY. Обогащение пропущено.")
        return

    async with AsyncSessionLocal() as db, httpx.AsyncClient(timeout=15.0) as client:
        res = await db.execute(
            select(Movie).where(Movie.imdb_id.is_not(None)).limit(limit)
        )
        movies = list(res.scalars().all())
        updated = 0

        for m in movies:
            changed = False
            # 1. TMDB по imdb_id (постер, русское название, сюжет, оператор)
            if settings.tmdb_api_key and m.tmdb_id is None and m.imdb_id:
                r = await client.get(
                    f"https://api.themoviedb.org/3/find/{m.imdb_id}",
                    params={
                        "api_key": settings.tmdb_api_key,
                        "external_source": "imdb_id",
                        "language": "ru-RU",
                    },
                )
                if r.status_code == 200:
                    hits = r.json().get("movie_results", [])
                    if hits:
                        hit = hits[0]
                        m.tmdb_id = hit["id"]
                        m.title_ru = hit.get("title") or m.title_ru
                        m.overview = hit.get("overview") or m.overview
                        if hit.get("poster_path"):
                            m.poster_url = f"https://image.tmdb.org/t/p/w500{hit['poster_path']}"
                        changed = True

            # 2. Кинопоиск Unofficial API по imdb_id
            if settings.kinopoisk_api_key and m.kp_rating is None and m.imdb_id:
                kr = await client.get(
                    "https://kinopoiskapiunofficial.tech/api/v2.2/films",
                    headers={"X-API-KEY": settings.kinopoisk_api_key},
                    params={"imdbId": m.imdb_id},
                )
                if kr.status_code == 200:
                    items = kr.json().get("items", [])
                    if items:
                        kp_item = items[0]
                        m.kp_id = kp_item.get("kinopoiskId")
                        m.kp_rating = kp_item.get("ratingKinopoisk")
                        if kp_item.get("nameRu"):
                            m.title_ru = kp_item["nameRu"]
                        if kp_item.get("posterUrlPreview") and not m.poster_url:
                            m.poster_url = kp_item["posterUrlPreview"]
                        changed = True

            if changed:
                m.vibe_embedding = encode_vibe_text(
                    " ".join([m.title_ru, m.title_orig, m.overview] + (m.genres or []) + (m.keywords or []))
                )
                updated += 1

        await db.commit()
        print(f"Обогащено фильмов: {updated}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    asyncio.run(enrich_batch(args.limit))
