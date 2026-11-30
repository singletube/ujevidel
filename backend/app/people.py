"""
Канонические идентификаторы персон.

В базе фильмов персоны исторически хранятся просто именами в JSONB-полях
(directors, cinematographers, cast_members). Одно и то же имя может приходить
в разном виде:

    «Тим Роббинс», «Роббинс, Тим», «Тим Роббинс (актёр)»

Из-за этого признаки персон в нейросети и граф предпочтений пользователя
разъезжались на несколько разных сущностей. Здесь мы строим стабильный
канонический ключ персоны, не зависящий от порядка слов, пунктуации и
уточнений в скобках.

Дополнительно ведём реестр people — задел под внешние ID (IMDb nconst,
TMDB person id, Кинопоиск person id). Пока ключи TMDB/KP не заданы, реальные
ID заполняются только для режиссёров из дампа IMDb.
"""

import re
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Movie, Person
from app.search_utils import normalize_ru

# Хвостовые уточнения вида «(актёр)», «(режиссёр)», «(I)».
_DISAMBIGUATION = re.compile(r"\s*\([^()]*\)\s*$")
_SPACES = re.compile(r"\s+")

_EXTERNAL_FIELDS = {"imdb_nconst", "tmdb_id", "kp_id"}


def display_person_name(name: str) -> str:
    """Возвращает человекочитаемое имя: «Роббинс, Тим» -> «Тим Роббинс»."""
    text = (name or "").strip()
    text = _DISAMBIGUATION.sub("", text)
    text = _SPACES.sub(" ", text).strip()
    if "," in text:
        surname, rest = text.split(",", 1)
        surname, rest = surname.strip(), rest.strip()
        if surname and rest:
            text = f"{rest} {surname}"
    return text


def _person_tokens(name: str) -> list[str]:
    return [token for token in normalize_ru(display_person_name(name)).split() if token]


def person_key(name: str) -> str:
    """
    Стабильный ключ персоны: без регистра, ё, пунктуации и порядка слов.

    «Фриман, Морган» == «Морган Фриман» == «Морган Фриман (актёр)».
    Пробелы внутри ключа не нужны: «Ди Каприо» и «ДиКаприо» дают один ключ.
    """
    return "".join(sorted(_person_tokens(name)))


async def sync_people_from_pairs(
    db: AsyncSession,
    pairs: Iterable[tuple[str, str]],
    *,
    imdb_links: dict[str, str] | None = None,
) -> dict[str, int]:
    """
    Создаёт/обновляет реестр персон по парам (роль, имя).

    Роль сейчас не хранится в people (человек может быть и режиссёром, и
    актёром), но пара оставлена в API, чтобы вызывающий код явно описывал
    источник имени. imdb_links: {имя: nconst}.
    """
    collected: dict[str, dict[str, object]] = {}
    for _, raw in pairs:
        key = person_key(raw)
        if not key:
            continue
        entry = collected.setdefault(
            key,
            {"display_name": display_person_name(raw), "aliases": set()},
        )
        cleaned = _SPACES.sub(" ", (raw or "").strip())
        if cleaned:
            entry["aliases"].add(cleaned)  # type: ignore[union-attr]

    if not collected:
        return {"seen": 0, "created": 0, "aliases_added": 0, "imdb_linked": 0}

    res = await db.execute(select(Person).where(Person.key.in_(list(collected))))
    existing = {person.key: person for person in res.scalars().all()}

    created = 0
    aliases_added = 0
    for key, entry in collected.items():
        aliases = sorted(entry["aliases"])  # type: ignore[arg-type]
        person = existing.get(key)
        if person is None:
            person = Person(
                key=key,
                display_name=str(entry["display_name"]),
                aliases=aliases,
            )
            db.add(person)
            existing[key] = person
            created += 1
            continue

        old_aliases = list(person.aliases or [])
        merged = sorted(set(old_aliases) | set(aliases))
        if merged != old_aliases:
            aliases_added += len(set(merged) - set(old_aliases))
            person.aliases = merged

    imdb_linked = 0
    if imdb_links:
        imdb_linked = await link_external_person_ids(db, "imdb_nconst", imdb_links)

    await db.flush()
    return {
        "seen": len(collected),
        "created": created,
        "aliases_added": aliases_added,
        "imdb_linked": imdb_linked,
    }


async def sync_people_from_movies(db: AsyncSession, movies: Iterable[Movie]) -> dict[str, int]:
    """Собирает персон из всех ролей фильмов и обновляет реестр."""
    pairs: list[tuple[str, str]] = []
    for movie in movies:
        for name in movie.directors or []:
            pairs.append(("director", name))
        for name in movie.cinematographers or []:
            pairs.append(("cinematographer", name))
        for name in movie.cast_members or []:
            pairs.append(("actor", name))
    return await sync_people_from_pairs(db, pairs)


async def link_external_person_ids(
    db: AsyncSession,
    field: str,
    links: dict[str, object],
    *,
    overwrite: bool = False,
) -> int:
    """
    Привязывает внешние ID к персонам: {имя: id}.

    Используется для IMDb nconst сейчас и для TMDB/KP id, когда появятся ключи.
    Значение не перезаписывается, если у персоны уже есть другой ID
    (если не передан overwrite=True).
    """
    if field not in _EXTERNAL_FIELDS:
        raise ValueError(f"Неизвестное поле персоны: {field}")
    if not links:
        return 0

    keys = [key for key in (person_key(name) for name in links) if key]
    if not keys:
        return 0

    res = await db.execute(select(Person).where(Person.key.in_(keys)))
    by_key = {person.key: person for person in res.scalars().all()}

    linked = 0
    for name, value in links.items():
        if value in (None, "", 0):
            continue
        person = by_key.get(person_key(name))
        if person is None:
            continue
        current = getattr(person, field)
        if current in (None, "", 0) or overwrite:
            if current != value:
                setattr(person, field, value)
                linked += 1
    await db.flush()
    return linked
