import re
from difflib import SequenceMatcher

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Movie

STOP_WORDS = {
    "в", "на", "и", "с", "по", "из", "к", "о", "от", "до", "за",
    "как", "или", "для", "про", "при", "под", "над", "без", "у", "а", "но",
    "the", "and", "of", "in", "on", "to", "a", "an",
}


def normalize_ru(text: str) -> str:
    """Приводит текст к нижнему регистру, меняет ё->е и убирает пунктуацию."""
    cleaned = (text or "").lower().replace("ё", "е")
    cleaned = re.sub(r"[^a-zа-я0-9\s]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_stems(query: str) -> list[str]:
    """
    Извлекает устойчивые к падежам стеммы из запроса.
    Например: "как леха чеснок вез витьку штыря" -> ['лех', 'чесн', 'вез', 'вить', 'штыр'].
    """
    norm = normalize_ru(query)
    stems: list[str] = []
    for tok in norm.split():
        if tok in STOP_WORDS or len(tok) < 2:
            continue
        if len(tok) >= 6:
            stems.append(tok[: max(4, len(tok) - 2)])
        elif len(tok) == 5:
            stems.append(tok[:4])
        elif len(tok) >= 3:
            stems.append(tok[:3])
        else:
            stems.append(tok)
    return list(dict.fromkeys(stems))


async def fuzzy_search_movies(
    db: AsyncSession,
    query: str,
    exclude_ids: set[int] | None = None,
    limit: int = 20,
) -> list[Movie]:
    """
    Ищет фильмы по нечеткому совпадению:
    - независимость от порядка слов ("леха чеснок вез витьку штыря" -> "Как Витька Чеснок вёз Лёху Штыря...")
    - устойчивость к ё/е и падежам
    - поиск также по режиссерам и актерам
    """
    norm_q = normalize_ru(query)
    if not norm_q:
        return []

    stems = extract_stems(query)
    title_expr = func.replace(
        func.lower(Movie.title_ru + " " + Movie.title_orig),
        "ё",
        "е",
    )
    directors_expr = func.replace(func.lower(cast(Movie.directors, String)), "ё", "е")
    cast_expr = func.replace(func.lower(cast(Movie.cast_members, String)), "ё", "е")

    conditions = [
        title_expr.ilike(f"%{norm_q}%"),
        directors_expr.ilike(f"%{norm_q}%"),
        cast_expr.ilike(f"%{norm_q}%"),
    ]
    for st in stems:
        conditions.append(title_expr.ilike(f"%{st}%"))
        if len(st) >= 4:
            conditions.append(directors_expr.ilike(f"%{st}%"))
            conditions.append(cast_expr.ilike(f"%{st}%"))

    stmt = select(Movie).where(or_(*conditions)).where(~Movie.title_ru.ilike("%сериал%"))
    if exclude_ids:
        stmt = stmt.where(Movie.id.not_in(exclude_ids))

    res = await db.execute(stmt.limit(120))
    candidates = list(res.scalars().all())

    if not candidates:
        # Фоллбэк через триграммное сходство pg_trgm, если пользователь сильно опечатался
        try:
            trgm_stmt = (
                select(Movie)
                .where(func.word_similarity(norm_q, title_expr) > 0.25)
                .where(~Movie.title_ru.ilike("%сериал%"))
            )
            if exclude_ids:
                trgm_stmt = trgm_stmt.where(Movie.id.not_in(exclude_ids))
            trgm_res = await db.execute(trgm_stmt.limit(40))
            candidates = list(trgm_res.scalars().all())
        except Exception:
            candidates = []

    scored: list[tuple[float, int, Movie]] = []
    for m in candidates:
        hay_title = normalize_ru(f"{m.title_ru} {m.title_orig}")
        hay_people = normalize_ru(" ".join((m.directors or []) + (m.cast_members or [])))
        hay_all = f"{hay_title} {hay_people}"

        if stems:
            matched_stems = sum(1 for st in stems if st in hay_all)
            stem_ratio = matched_stems / len(stems)
        else:
            matched_stems = 1 if norm_q in hay_all else 0
            stem_ratio = float(matched_stems)

        exact_bonus = 0.45 if norm_q in hay_title else (0.25 if norm_q in hay_people else 0.0)
        sim_ratio = SequenceMatcher(None, norm_q, hay_title).ratio()

        # Отсекаем случайный шум
        if stems:
            min_needed = 1.0 if len(stems) == 1 else (0.5 if len(stems) <= 3 else 0.4)
            if stem_ratio < min_needed and exact_bonus == 0.0 and sim_ratio < 0.45:
                continue

        total_score = stem_ratio * 2.0 + exact_bonus + sim_ratio * 0.5
        popularity = (m.kp_votes or 0) + (m.imdb_votes or 0)
        scored.append((total_score, popularity, m))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [m for _, _, m in scored[:limit]]
