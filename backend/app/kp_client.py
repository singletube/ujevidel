import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Movie
from ml.vibe_encoder import encode_vibe_text


async def search_and_import_from_kp(
    db: AsyncSession,
    query: str,
    limit: int = 8,
) -> list[Movie]:
    """
    Ищет полнометражные фильмы (без сериалов) через API Кинопоиска
    (kinopoiskapiunofficial.tech или api.kinopoisk.dev) и импортирует их в PostgreSQL
    без локального хранения картинок (постеры подтянутся по kp_id).
    """
    q = (query or "").strip()
    if not q:
        return []

    parsed_items: list[dict] = []

    if settings.kinopoisk_api_key:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    "https://kinopoiskapiunofficial.tech/api/v2.1/films/search-by-keyword",
                    headers={"X-API-KEY": settings.kinopoisk_api_key},
                    params={"keyword": q, "page": 1},
                )
                if r.status_code == 200:
                    for f in r.json().get("films", []):
                        if f.get("type") not in (None, "FILM"):
                            continue
                        kp_id = f.get("filmId")
                        if not kp_id:
                            continue
                        year_raw = str(f.get("year") or "2000")
                        year = int(year_raw[:4]) if year_raw[:4].isdigit() else 2000
                        rating_raw = str(f.get("rating") or "")
                        try:
                            kp_rating = float(rating_raw) if rating_raw and "%" not in rating_raw else None
                        except ValueError:
                            kp_rating = None
                        parsed_items.append(
                            {
                                "kp_id": int(kp_id),
                                "title_ru": f.get("nameRu") or f.get("nameEn") or q,
                                "title_orig": f.get("nameEn") or f.get("nameRu") or q,
                                "release_year": year,
                                "runtime_minutes": None,
                                "overview": f.get("description") or "",
                                "genres": [g["genre"].capitalize() for g in f.get("genres", []) if g.get("genre")],
                                "countries": [c["country"] for c in f.get("countries", []) if c.get("country")],
                                "kp_rating": kp_rating,
                                "kp_votes": f.get("ratingVoteCount"),
                            }
                        )
        except Exception:
            pass

    if not parsed_items and settings.kinopoisk_dev_key:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    "https://api.kinopoisk.dev/v1.4/movie/search",
                    headers={"X-API-KEY": settings.kinopoisk_dev_key},
                    params={"query": q, "limit": 10},
                )
                if r.status_code == 200:
                    for doc in r.json().get("docs", []):
                        if doc.get("isSeries") or doc.get("type") not in (None, "movie"):
                            continue
                        kp_id = doc.get("id")
                        if not kp_id:
                            continue
                        rating_obj = doc.get("rating") or {}
                        votes_obj = doc.get("votes") or {}
                        parsed_items.append(
                            {
                                "kp_id": int(kp_id),
                                "title_ru": doc.get("name") or doc.get("alternativeName") or q,
                                "title_orig": doc.get("alternativeName") or doc.get("name") or q,
                                "release_year": int(doc.get("year") or 2000),
                                "runtime_minutes": doc.get("movieLength"),
                                "overview": doc.get("description") or doc.get("shortDescription") or "",
                                "genres": [g["name"].capitalize() for g in doc.get("genres", []) if g.get("name")],
                                "countries": [c["name"] for c in doc.get("countries", []) if c.get("name")],
                                "kp_rating": rating_obj.get("kp"),
                                "kp_votes": votes_obj.get("kp"),
                                "imdb_rating": rating_obj.get("imdb"),
                                "imdb_votes": votes_obj.get("imdb"),
                            }
                        )
        except Exception:
            pass

    imported: list[Movie] = []
    for item in parsed_items[:limit]:
        existing = await db.execute(select(Movie).where(Movie.kp_id == item["kp_id"]))
        movie = existing.scalar_one_or_none()
        if movie is None:
            vibe_text = " ".join(
                [item["title_ru"], item["title_orig"], item.get("overview", "")]
                + item.get("genres", [])
            )
            movie = Movie(
                kp_id=item["kp_id"],
                title_ru=item["title_ru"],
                title_orig=item["title_orig"],
                release_year=item["release_year"],
                runtime_minutes=item.get("runtime_minutes"),
                overview=item.get("overview", ""),
                genres=item.get("genres", []),
                countries=item.get("countries", []),
                directors=[],
                cinematographers=[],
                cast_members=[],
                keywords=[],
                kp_rating=item.get("kp_rating"),
                kp_votes=item.get("kp_votes"),
                imdb_rating=item.get("imdb_rating"),
                imdb_votes=item.get("imdb_votes"),
                vibe_embedding=encode_vibe_text(vibe_text),
                criteria_profile={},
            )
            db.add(movie)
            imported.append(movie)

    if imported:
        await db.commit()
        for m in imported:
            await db.refresh(m)

    return imported
