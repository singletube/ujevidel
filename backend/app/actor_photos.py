"""
Поиск фотографий актеров без локального хранения картинок.

Источники (по убыванию приоритета):
1. TMDB (если задан TMDB_API_KEY) — лучшие портреты;
2. Википедия (ru, затем en) — работает без ключей;
3. Кинопоиск Dev API (если задан KINOPOISK_DEV_KEY).

Найденные ссылки кэшируются в таблице person_photos, чтобы не дергать
внешние сервисы на каждый запрос. Отрицательный результат тоже кэшируется,
но перепроверяется через NEGATIVE_TTL.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import PersonPhoto
from app.search_utils import normalize_ru

NEGATIVE_TTL = timedelta(days=14)
HTTP_TIMEOUT = 6.0
MAX_PARALLEL_LOOKUPS = 4
# Wikimedia требует осмысленный User-Agent с контактом, иначе отвечает 403.
USER_AGENT = "Ujevidel/0.1 (personal movie taste tracker; contact: ujevidel@example.com) httpx"

_PERSON_HINTS = (
    "акт",
    "actor",
    "actress",
    "режисс",
    "director",
    "певиц",
    "singer",
    "комик",
    "comedian",
)

# Картинки, которые не являются портретом человека
_BAD_IMAGE_HINTS = (
    "autograph",
    "signature",
    "подпись",
    "автограф",
    "avtograf",
    "logo",
    "seal",
    "coat_of_arms",
    "coat of arms",
    "flag",
    "map",
    "icon",
    "symbol",
    "screenshot",
    "poster",
    "cover",
    "book",
    "stamp",
    "diagram",
    "chart",
    "monument",
    "памятник",
    "graffiti",
    "sculpture",
    "statue_of",
    "bust_of",
    "grave_of",
    "tomb_of",
    "tombstone",
    "могила",
)


def actor_key(name: str) -> str:
    """Нормализованный ключ персоны: нижний регистр, ё->е, без пунктуации."""
    return normalize_ru(name)


def _name_matches(candidate: str, target: str) -> bool:
    """Мягкая проверка, что найденная страница/персона — это нужный человек."""
    cand = actor_key(candidate)
    tgt = actor_key(target)
    if not cand or not tgt:
        return False

    # Сравниваем и с пробелами, и без: «Ди Каприо» == «ДиКаприо»
    cand_compact = cand.replace(" ", "")
    tgt_compact = tgt.replace(" ", "")
    if (
        cand == tgt
        or tgt in cand
        or cand in tgt
        or cand_compact == tgt_compact
        or tgt_compact in cand_compact
        or cand_compact in tgt_compact
    ):
        return True

    # Сравниваем по токенам с допуском на опечатки и разную транслитерацию:
    # «Морган Фриман» (база) и «Фримен, Морган» (Википедия) должны совпасть.
    target_tokens = [t for t in tgt.split() if len(t) >= 4]
    if not target_tokens:
        return False
    cand_tokens = [t for t in cand.split() if t]

    def _best_ratio(token: str) -> float:
        return max(
            (SequenceMatcher(None, token, ct).ratio() for ct in cand_tokens),
            default=0.0,
        )

    # Все значимые части имени (имя и фамилия) должны найтись в названии страницы.
    return all(_best_ratio(token) >= 0.8 for token in target_tokens)


def _clean_url(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.startswith("utm_")
    ]
    cleaned = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    return cleaned or None


def _looks_like_portrait(url: str | None) -> bool:
    """Отсекаем автографы, гербы, карты, постеры и прочие не-портреты."""
    if not url:
        return False
    low = unquote(url).lower()
    if low.endswith(".svg") or ".svg/" in low or low.endswith(".svg.png"):
        return False
    return not any(hint in low for hint in _BAD_IMAGE_HINTS)


def _file_path_url(lang: str, filename: str) -> str:
    """Ссылка на файл Википедии/Викисклада с ресайзом до 300px."""
    return (
        f"https://{lang}.wikipedia.org/wiki/Special:FilePath/"
        f"{quote(filename.replace(' ', '_'))}?width=300"
    )


async def _from_tmdb(client: httpx.AsyncClient, name: str) -> tuple[str | None, str | None]:
    if not settings.tmdb_api_key:
        return None, None
    try:
        r = await client.get(
            "https://api.themoviedb.org/3/search/person",
            params={
                "api_key": settings.tmdb_api_key,
                "query": name,
                "language": "ru-RU",
                "include_adult": "false",
            },
        )
        if r.status_code != 200:
            return None, None
        for person in r.json().get("results", [])[:5]:
            if not person.get("profile_path"):
                continue
            if person.get("known_for_department") not in (None, "Acting"):
                continue
            if _name_matches(person.get("name") or person.get("original_name") or "", name):
                return _clean_url(f"https://image.tmdb.org/t/p/w300{person['profile_path']}"), "tmdb"
    except Exception:
        pass
    return None, None


async def _get_json(
    client: httpx.AsyncClient, url: str, **kwargs
) -> httpx.Response:
    """GET с одним повтором при 429 (rate limit)."""
    response = await client.get(url, **kwargs)
    if response.status_code == 429:
        await asyncio.sleep(1.5)
        response = await client.get(url, **kwargs)
    return response


async def _from_wikidata(
    client: httpx.AsyncClient, qid: str
) -> tuple[str | None, str | None]:
    """Запасной источник — изображение P18 из Wikidata (обычно хороший портрет)."""
    try:
        r = await _get_json(
            client,
            f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json",
            params={"origin": "*"},
        )
        if r.status_code != 200:
            return None, None
        entity = (r.json().get("entities") or {}).get(qid) or {}
        for claim in (entity.get("claims") or {}).get("P18", []):
            filename = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if not filename:
                continue
            url = (
                "https://commons.wikimedia.org/wiki/Special:FilePath/"
                f"{quote(filename.replace(' ', '_'))}?width=300"
            )
            if _looks_like_portrait(url):
                return url, "wikidata"
    except Exception:
        pass
    return None, None


async def _from_wikipedia(
    client: httpx.AsyncClient, name: str, lang: str
) -> tuple[str | None, str | None]:
    suffix = "актёр" if lang == "ru" else "actor"
    try:
        r = await _get_json(
            client,
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "origin": "*",
                "generator": "search",
                "gsrsearch": f"{name} {suffix}",
                "gsrlimit": 5,
                "prop": "pageimages|description|pageprops",
                "piprop": "thumbnail",
                "pithumbsize": 300,
            },
        )
        if r.status_code != 200:
            return None, None

        pages = ((r.json().get("query") or {}).get("pages") or {}).values()
        fallback_qid: str | None = None

        for page in sorted(pages, key=lambda p: p.get("index", 99)):
            if not _name_matches(page.get("title") or "", name):
                continue
            desc = (page.get("description") or "").lower()
            if desc and not any(hint in desc for hint in _PERSON_HINTS):
                continue

            props = page.get("pageprops") or {}
            qid = props.get("wikibase_item")
            if qid and fallback_qid is None:
                fallback_qid = qid

            # 1) Обычный thumbnail страницы — самый быстрый вариант
            thumb = _clean_url((page.get("thumbnail") or {}).get("source"))
            if _looks_like_portrait(thumb):
                return thumb, f"wikipedia:{lang}"

            # 2) «Свободная» картинка страницы (иногда лучше thumbnail)
            free = props.get("page_image_free")
            if free:
                free_url = _file_path_url(lang, free)
                if _looks_like_portrait(free_url):
                    return free_url, f"wikipedia:{lang}"

        # 3) Если на странице только автограф/герб — берем P18 из Wikidata
        if fallback_qid:
            return await _from_wikidata(client, fallback_qid)
    except Exception:
        pass
    return None, None


async def _from_kp_dev(client: httpx.AsyncClient, name: str) -> tuple[str | None, str | None]:
    if not settings.kinopoisk_dev_key:
        return None, None
    try:
        r = await client.get(
            "https://api.kinopoisk.dev/v1.4/person/search",
            headers={"X-API-KEY": settings.kinopoisk_dev_key},
            params={"query": name, "limit": 5},
        )
        if r.status_code != 200:
            return None, None
        for person in r.json().get("docs", [])[:5]:
            photo = _clean_url(person.get("photo"))
            if not photo:
                continue
            if _name_matches(person.get("name") or person.get("enName") or "", name):
                return photo, "kinopoisk"
    except Exception:
        pass
    return None, None


async def _lookup_photo(client: httpx.AsyncClient, name: str) -> tuple[str | None, str | None]:
    for provider in (_from_tmdb, lambda c, n: _from_wikipedia(c, n, "ru"), lambda c, n: _from_wikipedia(c, n, "en"), _from_kp_dev):
        url, source = await provider(client, name)
        if url:
            return url, source
    return None, None


def _is_fresh(row: PersonPhoto | None, now: datetime) -> bool:
    if row is None:
        return False
    if row.photo_url:
        return True
    updated = row.updated_at
    if updated is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return (now - updated) < NEGATIVE_TTL


async def resolve_actor_photos(
    db: AsyncSession,
    names: list[str],
    allow_network: bool = True,
) -> dict[str, str | None]:
    """
    Возвращает {исходное_имя: url_фото | None}.
    Сначала читает кэш, затем параллельно ищет недостающие фото и сохраняет их.
    """
    unique: dict[str, str] = {}
    for raw in names:
        name = (raw or "").strip()
        if name:
            unique.setdefault(actor_key(name), name)
    if not unique:
        return {}

    now = datetime.now(timezone.utc)
    rows_res = await db.execute(
        select(PersonPhoto).where(PersonPhoto.name_key.in_(list(unique.keys())))
    )
    cache = {row.name_key: row for row in rows_res.scalars().all()}

    to_fetch = [display for key, display in unique.items() if not _is_fresh(cache.get(key), now)]
    fetched: dict[str, tuple[str | None, str | None]] = {}

    if to_fetch and allow_network:
        semaphore = asyncio.Semaphore(MAX_PARALLEL_LOOKUPS)

        async with httpx.AsyncClient(
            timeout=HTTP_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        ) as client:

            async def one(display: str) -> tuple[str, str | None, str | None]:
                async with semaphore:
                    try:
                        url, source = await _lookup_photo(client, display)
                    except Exception:
                        url, source = None, None
                    return display, url, source

            for display, url, source in await asyncio.gather(*(one(n) for n in to_fetch)):
                fetched[display] = (url, source)

        if fetched:
            values = [
                {
                    "name_key": actor_key(display),
                    "name": display,
                    "photo_url": url,
                    "source": source or "none",
                    "updated_at": now,
                }
                for display, (url, source) in fetched.items()
            ]
            stmt = pg_insert(PersonPhoto).values(values)
            stmt = stmt.on_conflict_do_update(
                index_elements=[PersonPhoto.name_key],
                set_={
                    "name": stmt.excluded.name,
                    "photo_url": stmt.excluded.photo_url,
                    "source": stmt.excluded.source,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            await db.execute(stmt)
            await db.commit()

    result: dict[str, str | None] = {}
    for key, display in unique.items():
        if display in fetched:
            result[display] = fetched[display][0]
        else:
            row = cache.get(key)
            result[display] = row.photo_url if row else None
    return result
