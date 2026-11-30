"""
Массовая загрузка официальных дампов IMDb (только полнометражные фильмы: titleType == 'movie').
Позволяет загрузить 50 000 - 100 000+ фильмов с оценками, режиссерами и актерами.

Запуск из backend/:
    python -m scripts.ingest_imdb --min-votes 1500 --limit 25000
"""

import argparse
import asyncio
import csv
import gzip
from pathlib import Path

import httpx
from sqlalchemy.dialects.postgresql import insert

from app.database import AsyncSessionLocal, init_db
from app.models import Movie
from app.people import sync_people_from_pairs
from ml.vibe_encoder import encode_vibe_text

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
IMDB_BASE = "https://datasets.imdbws.com"
FILES = [
    "title.basics.tsv.gz",
    "title.ratings.tsv.gz",
    "title.crew.tsv.gz",
    "name.basics.tsv.gz",
]


async def download_if_missing(filename: str) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    target = RAW_DIR / filename
    if target.exists():
        return target
    url = f"{IMDB_BASE}/{filename}"
    print(f"Скачиваю {url}...")
    async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            with target.open("wb") as f:
                async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                    f.write(chunk)
    return target


async def run_ingest(min_votes: int, limit: int) -> None:
    await init_db()
    for fname in FILES:
        await download_if_missing(fname)

    # 1. Рейтинги
    ratings: dict[str, tuple[float, int]] = {}
    with gzip.open(RAW_DIR / "title.ratings.tsv.gz", "rt", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            votes = int(row["numVotes"])
            if votes >= min_votes:
                ratings[row["tconst"]] = (float(row["averageRating"]), votes)

    # 2. Фильмы (строго titleType == 'movie')
    candidates = []
    with gzip.open(RAW_DIR / "title.basics.tsv.gz", "rt", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if row["titleType"] != "movie" or row["isAdult"] == "1":
                continue
            tconst = row["tconst"]
            if tconst not in ratings:
                continue
            year_str = row["startYear"]
            if not year_str.isdigit():
                continue
            rt_str = row["runtimeMinutes"]
            runtime = int(rt_str) if rt_str.isdigit() else None
            genres = [] if row["genres"] == "\\N" else row["genres"].split(",")
            score, votes = ratings[tconst]
            candidates.append(
                {
                    "imdb_id": tconst,
                    "title_ru": row["primaryTitle"],
                    "title_orig": row["originalTitle"],
                    "release_year": int(year_str),
                    "runtime_minutes": runtime,
                    "genres": genres,
                    "imdb_rating": score,
                    "imdb_votes": votes,
                }
            )

    candidates.sort(key=lambda x: x["imdb_votes"], reverse=True)
    candidates = candidates[:limit]
    wanted_ids = {c["imdb_id"] for c in candidates}

    # 3. Режиссеры
    crew_map: dict[str, list[str]] = {}
    needed_names: set[str] = set()
    with gzip.open(RAW_DIR / "title.crew.tsv.gz", "rt", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if row["tconst"] in wanted_ids and row["directors"] != "\\N":
                dirs = row["directors"].split(",")[:2]
                crew_map[row["tconst"]] = dirs
                needed_names.update(dirs)

    names_map: dict[str, str] = {}
    with gzip.open(RAW_DIR / "name.basics.tsv.gz", "rt", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if row["nconst"] in needed_names:
                names_map[row["nconst"]] = row["primaryName"]

    # Одно имя может встретиться у разных nconst (тёзки) — такие связи не
    # проставляем, чтобы не приклеить чужой IMDb ID.
    name_to_nconst: dict[str, str] = {}
    ambiguous: set[str] = set()
    for nconst, name in names_map.items():
        if name in name_to_nconst and name_to_nconst[name] != nconst:
            ambiguous.add(name)
        name_to_nconst[name] = nconst
    for name in ambiguous:
        name_to_nconst.pop(name, None)

    async with AsyncSessionLocal() as db:
        batch = []
        for c in candidates:
            dirs = [names_map[nid] for nid in crew_map.get(c["imdb_id"], []) if nid in names_map]
            vibe_vec = encode_vibe_text(" ".join([c["title_orig"]] + c["genres"] + dirs))
            batch.append(
                {
                    **c,
                    "overview": "",
                    "countries": [],
                    "directors": dirs,
                    "cinematographers": [],
                    "cast_members": [],
                    "keywords": [],
                    "vibe_embedding": vibe_vec,
                    "criteria_profile": {},
                }
            )
            if len(batch) >= 500:
                stmt = insert(Movie).values(batch).on_conflict_do_nothing(index_elements=["imdb_id"])
                await db.execute(stmt)
                await db.commit()
                batch.clear()
        if batch:
            stmt = insert(Movie).values(batch).on_conflict_do_nothing(index_elements=["imdb_id"])
            await db.execute(stmt)
            await db.commit()

        # Реестр персон: канонические ключи + IMDb nconst для режиссёров.
        people_stats = await sync_people_from_pairs(
            db,
            [("director", name) for name in name_to_nconst],
            imdb_links=name_to_nconst,
        )
        await db.commit()

    print(f"Импорт IMDb завершен: обработано {len(candidates)} полнометражных фильмов.")
    print(
        "Реестр персон: "
        f"увидено {people_stats['seen']}, создано {people_stats['created']}, "
        f"привязано IMDb ID {people_stats['imdb_linked']}."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-votes", type=int, default=2000)
    parser.add_argument("--limit", type=int, default=10000)
    args = parser.parse_args()
    asyncio.run(run_ingest(args.min_votes, args.limit))
