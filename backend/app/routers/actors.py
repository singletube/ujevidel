from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.actor_photos import actor_key, resolve_actor_photos
from app.auth import get_current_user
from app.database import get_db
from app.models import FavoriteActor, PersonPhoto, User
from app.people import person_key
from app.schemas import ActorSearchItem, FavoriteActorOut

router = APIRouter(prefix="/api/actors", tags=["actors"])

_SEARCH_SQL = text(
    """
    SELECT actor_name AS name, COUNT(*)::int AS movies_count
    FROM movies m
    CROSS JOIN LATERAL jsonb_array_elements_text(m.cast_members) AS actor_name
    WHERE (:q = '' OR actor_name ILIKE :pattern OR similarity(actor_name, :q) > 0.3)
    GROUP BY actor_name
    ORDER BY
        CASE WHEN :q = '' THEN 0 ELSE similarity(actor_name, :q) END DESC,
        movies_count DESC,
        actor_name ASC
    LIMIT :limit
    """
)

_SEARCH_SQL_FALLBACK = text(
    """
    SELECT actor_name AS name, COUNT(*)::int AS movies_count
    FROM movies m
    CROSS JOIN LATERAL jsonb_array_elements_text(m.cast_members) AS actor_name
    WHERE (:q = '' OR actor_name ILIKE :pattern)
    GROUP BY actor_name
    ORDER BY movies_count DESC, actor_name ASC
    LIMIT :limit
    """
)


class FavoriteActorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


async def _load_favorites(db: AsyncSession, user_id: int) -> list[FavoriteActor]:
    res = await db.execute(
        select(FavoriteActor)
        .where(FavoriteActor.user_id == user_id)
        .order_by(FavoriteActor.created_at.asc())
    )
    return list(res.scalars().all())


async def _fill_missing_photos(db: AsyncSession, favorites: list[FavoriteActor]) -> None:
    missing = [a.name for a in favorites if not a.photo_url]
    if not missing:
        return
    photos = await resolve_actor_photos(db, missing)
    changed = False
    for actor in favorites:
        url = photos.get(actor.name)
        if url and not actor.photo_url:
            actor.photo_url = url
            changed = True
    if changed:
        await db.commit()


@router.get("/search", response_model=list[ActorSearchItem])
async def search_actors(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=12, ge=1, le=30),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Поиск актеров по базе фильмов. Фото отдает только из кэша — быстро."""
    query = q.strip().replace("%", "").replace("_", "")
    params = {
        "q": query.lower().replace("ё", "е"),
        "pattern": f"%{query}%",
        # Берём с запасом: разные написания одного человека схлопнутся ниже.
        "limit": min(limit * 3, 60),
    }
    try:
        rows = (await db.execute(_SEARCH_SQL, params)).all()
    except Exception:
        # Например, если pg_trgm недоступен: откатываем прерванную транзакцию
        # и пробуем упрощённый поиск без similarity().
        await db.rollback()
        rows = (await db.execute(_SEARCH_SQL_FALLBACK, params)).all()

    favorites = await _load_favorites(db, current_user.id)
    fav_by_person = {person_key(a.name): a for a in favorites}

    # «Тим Роббинс» и «Роббинс, Тим» — один человек: суммируем фильмы,
    # оставляем лучший вариант написания и одну карточку.
    canonical: dict[str, dict] = {}
    order: list[str] = []
    for row in rows:
        key = person_key(row.name) or actor_key(row.name)
        if not key:
            continue
        entry = canonical.get(key)
        if entry is None:
            entry = {"name": row.name, "movies_count": 0, "variants": []}
            canonical[key] = entry
            order.append(key)
        entry["movies_count"] += int(row.movies_count or 0)
        entry["variants"].append(row.name)

    cached_photos: dict[str, str | None] = {}
    variants = [name for entry in canonical.values() for name in entry["variants"]]
    if variants:
        res = await db.execute(
            select(PersonPhoto).where(
                PersonPhoto.name_key.in_([actor_key(name) for name in set(variants)])
            )
        )
        cached_photos = {row.name_key: row.photo_url for row in res.scalars().all()}

    items: list[ActorSearchItem] = []
    for key in order:
        entry = canonical[key]
        favorite = fav_by_person.get(key)
        if favorite and favorite.photo_url:
            photo = favorite.photo_url
        else:
            photo = next(
                (
                    cached_photos.get(actor_key(name))
                    for name in entry["variants"]
                    if cached_photos.get(actor_key(name))
                ),
                None,
            )
        items.append(
            ActorSearchItem(
                name=favorite.name if favorite else entry["name"],
                photo_url=photo,
                movies_count=int(entry["movies_count"] or 0),
                is_favorite=favorite is not None,
            )
        )
    return items[:limit]


@router.get("/photos")
async def get_actor_photos(
    names: list[str] = Query(default=[]),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Догружает фото для видимых карточек (кэш + внешние источники)."""
    cleaned = [n.strip() for n in names if n and n.strip()][:12]
    if not cleaned:
        return {}
    return await resolve_actor_photos(db, cleaned)


@router.get("/favorites", response_model=list[FavoriteActorOut])
async def list_favorite_actors(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    favorites = await _load_favorites(db, current_user.id)
    await _fill_missing_photos(db, favorites)
    return favorites


@router.post("/favorites", response_model=FavoriteActorOut, status_code=status.HTTP_201_CREATED)
async def add_favorite_actor(
    payload: FavoriteActorCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    name = " ".join(payload.name.split()).strip()
    key = actor_key(name)
    canonical = person_key(name)
    if not key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Пустое имя актера")

    existing = next(
        (
            a
            for a in await _load_favorites(db, current_user.id)
            if a.name_key == key or (canonical and person_key(a.name) == canonical)
        ),
        None,
    )
    if existing:
        if not existing.photo_url:
            await _fill_missing_photos(db, [existing])
        return existing

    photos = await resolve_actor_photos(db, [name])
    actor = FavoriteActor(
        user_id=current_user.id,
        name=name,
        name_key=key,
        photo_url=photos.get(name),
    )
    db.add(actor)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = next(
            (a for a in await _load_favorites(db, current_user.id) if a.name_key == key),
            None,
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Не удалось добавить актера",
            )
        return existing

    await db.refresh(actor)
    return actor


@router.delete("/favorites/{actor_id}")
async def remove_favorite_actor(
    actor_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(FavoriteActor).where(
            FavoriteActor.id == actor_id,
            FavoriteActor.user_id == current_user.id,
        )
    )
    actor = res.scalar_one_or_none()
    if actor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Актер не найден")
    await db.delete(actor)
    await db.commit()
    return {"status": "deleted", "actor_id": actor_id}
