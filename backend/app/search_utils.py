import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Movie

STOP_WORDS = {
    "в", "на", "и", "с", "по", "из", "к", "о", "от", "до", "за",
    "как", "или", "для", "про", "при", "под", "над", "без", "у", "а", "но",
    "фильм", "фильмы", "фильмов", "кино", "картина", "картины", "movie",
    "movies", "film", "films",
    "the", "and", "of", "in", "on", "to", "a", "an",
}

# Человеческие слова → значение в Movie.countries. Формы перечислены явно,
# чтобы «Советник» не превращался в запрос «советское кино».
_COUNTRY_FORMS: dict[str, set[str]] = {
    "СССР": {
        "ссср", "soviet", "совет", "советский", "советская", "советское",
        "советские", "советских", "советского", "советской", "советскую",
        "советским", "советскими",
    },
    "Россия": {
        "россия", "russia", "русский", "русская", "русское", "русские",
        "русских", "российский", "российская", "российское", "российские",
        "российских", "российского", "российской",
    },
    "США": {
        "сша", "usa", "америка", "американский", "американская",
        "американское", "американские", "американских", "голливуд",
        "голливудский", "голливудские",
    },
    "Великобритания": {
        "великобритания", "англия", "британия", "британский", "британская",
        "британское", "британские", "британских", "английский", "английская",
        "английское", "английские", "uk", "britain",
    },
    "Франция": {
        "франция", "французский", "французская", "французское",
        "французские", "французских", "france",
    },
    "Германия": {
        "германия", "немецкий", "немецкая", "немецкое", "немецкие",
        "немецких", "germany",
    },
    "Италия": {
        "италия", "итальянский", "итальянская", "итальянское",
        "итальянские", "итальянских", "italy",
    },
    "Испания": {
        "испания", "испанский", "испанская", "испанское", "испанские",
        "испанских", "spain",
    },
    "Япония": {
        "япония", "японский", "японская", "японское", "японские",
        "японских", "japan",
    },
    "Корея Южная": {
        "корея", "корейский", "корейская", "корейское", "корейские",
        "корейских", "korea", "южная корея", "корея южная",
    },
    "Индия": {
        "индия", "индийский", "индийская", "индийское", "индийские",
        "индийских", "india", "bollywood", "болливуд",
    },
    "Китай": {
        "китай", "китайский", "китайская", "китайское", "китайские",
        "китайских", "china",
    },
    "Швеция": {
        "швеция", "шведский", "шведская", "шведское", "шведские", "sweden",
    },
    "Дания": {
        "дания", "датский", "датская", "датское", "датские", "denmark",
    },
}

# Как страна может быть записана в БД (встречаются разные варианты).
_COUNTRY_DB_ALIASES: dict[str, list[str]] = {
    "СССР": ["СССР", "Soviet Union"],
    "Россия": ["Россия", "Russia"],
    "США": ["США", "USA", "United States"],
    "Великобритания": ["Великобритания", "UK", "United Kingdom"],
    "Франция": ["Франция", "France"],
    "Германия": ["Германия", "Germany", "ФРГ"],
    "Италия": ["Италия", "Italy"],
    "Испания": ["Испания", "Spain"],
    "Япония": ["Япония", "Japan"],
    "Корея Южная": ["Корея Южная", "Южная Корея", "South Korea", "Korea"],
    "Индия": ["Индия", "India"],
    "Китай": ["Китай", "China"],
    "Швеция": ["Швеция", "Sweden"],
    "Дания": ["Дания", "Denmark"],
}

_GENRE_FORMS: dict[str, set[str]] = {
    "Комедия": {
        "комедия", "комедии", "комедию", "комедией", "комедийный",
        "комедийная", "комедийное", "комедийные", "смешной", "смешная",
        "смешное", "смешные", "юмор", "веселое", "весёлое",
    },
    "Драма": {
        "драма", "драмы", "драму", "драмой", "драматический", "драматичная",
        "драматичное", "драматичные", "серьезное", "серьёзное",
    },
    "Триллер": {
        "триллер", "триллеры", "триллера", "триллеров", "напряжение",
        "саспенс",
    },
    "Ужасы": {
        "ужасы", "ужас", "ужасов", "хоррор", "хорроры", "страшный",
        "страшная", "страшное", "страшные",
    },
    "Боевик": {
        "боевик", "боевики", "боевика", "боевиков", "экшен", "action",
        "перестрелки", "драки",
    },
    "Фантастика": {
        "фантастика", "фантастики", "фантастику", "фантастический",
        "фантастическая", "фантастическое", "фантастические", "фантастиш",
        "sci-fi", "scifi", "космос", "будущее",
    },
    "Фэнтези": {
        "фэнтези", "фентези", "фэнтэзи", "fantasy", "волшебный",
        "волшебная", "волшебное", "волшебные", "сказка", "сказки",
        "сказочный", "сказочная",
    },
    "Детектив": {
        "детектив", "детективы", "детектива", "детективов", "расследование",
        "сыщик",
    },
    "Мелодрама": {
        "мелодрама", "мелодрамы", "мелодраму", "мелодраматический",
        "романтический", "романтическая", "романтическое", "романтика",
        "любовь", "про любовь",
    },
    "Криминал": {
        "криминал", "криминальный", "криминальная", "криминальное",
        "криминальные", "гангстеры", "мафия",
    },
    "Приключения": {
        "приключения", "приключение", "приключенческий", "приключенческая",
        "приключенческое", "приключенческие", "adventure",
    },
    "Мультфильм": {
        "мультфильм", "мультфильмы", "мультик", "мультики", "мультяшный",
        "анимация", "анимационный", "анимационная", "анимационное",
        "анимационные",
    },
    "Военный": {
        "военный", "военная", "военное", "военные", "война", "войны",
        "про войну", "боевые действия",
    },
    "История": {
        "история", "истории", "исторический", "историческая",
        "историческое", "исторические", "костюмный", "костюмная",
    },
    "Биография": {
        "биография", "биографии", "биографический", "биографическая",
        "биографическое", "биографические", "про жизнь",
    },
    "Семейный": {
        "семейный", "семейная", "семейное", "семейные", "для всей семьи",
        "детский", "детская", "детское", "детские",
    },
    "Спорт": {
        "спорт", "спортивный", "спортивная", "спортивное", "спортивные",
        "sport",
    },
    "Музыка": {
        "музыка", "музыкальный", "музыкальная", "музыкальное",
        "музыкальные", "мюзикл", "мюзиклы", "music",
    },
    "Документальный": {
        "документальный", "документальная", "документальное",
        "документальные", "документалка", "документалки",
    },
}

_GENRE_DB_ALIASES: dict[str, list[str]] = {
    "Мультфильм": ["Мультфильм", "Анимация", "Animation"],
    "История": ["История", "Исторический", "History"],
    "Биография": ["Биография", "Biography"],
    "Музыка": ["Музыка", "Мюзикл", "Music"],
}


@dataclass(frozen=True)
class SearchIntent:
    """Разобранный запрос: что искать текстом и какие фильтры применить."""

    cleaned: str
    countries: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    matched_terms: tuple[str, ...] = field(default=())


def normalize_ru(text: str) -> str:
    """Приводит текст к нижнему регистру, меняет ё->е и убирает пунктуацию."""
    cleaned = (text or "").lower().replace("ё", "е")
    cleaned = re.sub(r"[^a-zа-я0-9\s]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _match_country(token: str) -> str | None:
    for country, forms in _COUNTRY_FORMS.items():
        if token in forms:
            return country
    return None


def _match_genre(token: str) -> str | None:
    for genre, forms in _GENRE_FORMS.items():
        if token in forms:
            return genre
    return None


def parse_search_intent(query: str) -> SearchIntent:
    """
    Понимает запросы вида «советские комедии» или «американский триллер».

    Слова-страны и слова-жанры вынимаются из текста и превращаются в
    фильтры, а оставшиеся слова идут в обычный нечёткий поиск по названию.
    Благодаря этому «советские» не ищет фильм «Советник», а показывает
    кино, у которого в странах указан СССР.
    """
    norm = normalize_ru(query)
    if not norm:
        return SearchIntent(cleaned="")

    countries: list[str] = []
    genres: list[str] = []
    rest: list[str] = []
    matched: list[str] = []

    for token in norm.split():
        if token in STOP_WORDS:
            continue
        country = _match_country(token)
        if country:
            if country not in countries:
                countries.append(country)
            matched.append(token)
            continue
        genre = _match_genre(token)
        if genre:
            if genre not in genres:
                genres.append(genre)
            matched.append(token)
            continue
        rest.append(token)

    return SearchIntent(
        cleaned=" ".join(rest),
        countries=tuple(countries),
        genres=tuple(genres),
        matched_terms=tuple(matched),
    )


def country_condition(country: str):
    """SQL-условие «страна фильма содержит одно из написаний»."""
    aliases = _COUNTRY_DB_ALIASES.get(country, [country])
    countries_expr = func.lower(cast(Movie.countries, String))
    return or_(
        *[
            countries_expr.contains(f'"{alias.lower()}"', autoescape=True)
            for alias in aliases
        ]
    )


def genre_condition(genre: str):
    """SQL-условие «жанр фильма содержит одно из написаний»."""
    aliases = _GENRE_DB_ALIASES.get(genre, [genre])
    genres_expr = func.lower(cast(Movie.genres, String))
    return or_(
        *[
            genres_expr.contains(f'"{alias.lower()}"', autoescape=True)
            for alias in aliases
        ]
    )


def movie_matches_country(movie: Movie, country: str) -> bool:
    """Проверка страны на уже загруженном объекте Movie."""
    aliases = [a.lower() for a in _COUNTRY_DB_ALIASES.get(country, [country])]
    values = [str(value).lower() for value in (movie.countries or [])]
    return any(alias in value for value in values for alias in aliases)


def movie_matches_genre(movie: Movie, genre: str) -> bool:
    """Проверка жанра на уже загруженном объекте Movie."""
    aliases = [a.lower() for a in _GENRE_DB_ALIASES.get(genre, [genre])]
    values = [str(value).lower() for value in (movie.genres or [])]
    return any(alias == value or alias in value for value in values for alias in aliases)


def _intent_conditions(intent: SearchIntent) -> list:
    conditions = [country_condition(c) for c in intent.countries]
    conditions.extend(genre_condition(g) for g in intent.genres)
    return conditions


def _popularity_order():
    return (
        (func.coalesce(Movie.kp_votes, 0) + func.coalesce(Movie.imdb_votes, 0)).desc(),
        func.coalesce(Movie.kp_rating, Movie.imdb_rating, 0.0).desc(),
        Movie.id.asc(),
    )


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
    - поиск также по режиссерам, актерам, описанию и ключевым словам
    - страна и жанр из запроса ("советские комедии") работают как фильтры
    """
    intent = parse_search_intent(query)
    norm_q = intent.cleaned
    base_conditions = [~Movie.title_ru.ilike("%сериал%")]
    if exclude_ids:
        base_conditions.append(Movie.id.not_in(exclude_ids))

    intent_conditions = _intent_conditions(intent)

    # Запрос состоял только из страны/жанра: отдаём подходящие фильмы по
    # популярности, а не пытаемся искать текст «советские».
    if not norm_q:
        if not intent_conditions:
            return []
        stmt = (
            select(Movie)
            .where(*base_conditions, *intent_conditions)
            .order_by(*_popularity_order())
            .limit(limit)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    stems = extract_stems(norm_q)
    title_expr = func.replace(
        func.lower(Movie.title_ru + " " + Movie.title_orig),
        "ё",
        "е",
    )
    directors_expr = func.replace(func.lower(cast(Movie.directors, String)), "ё", "е")
    cast_expr = func.replace(func.lower(cast(Movie.cast_members, String)), "ё", "е")
    overview_expr = func.replace(func.lower(Movie.overview), "ё", "е")
    keywords_expr = func.replace(func.lower(cast(Movie.keywords, String)), "ё", "е")

    conditions = [
        title_expr.ilike(f"%{norm_q}%"),
        directors_expr.ilike(f"%{norm_q}%"),
        cast_expr.ilike(f"%{norm_q}%"),
        overview_expr.ilike(f"%{norm_q}%"),
        keywords_expr.ilike(f"%{norm_q}%"),
    ]
    for st in stems:
        conditions.append(title_expr.ilike(f"%{st}%"))
        if len(st) >= 4:
            conditions.append(directors_expr.ilike(f"%{st}%"))
            conditions.append(cast_expr.ilike(f"%{st}%"))
            conditions.append(keywords_expr.ilike(f"%{st}%"))

    stmt = (
        select(Movie)
        .where(*base_conditions, *intent_conditions, or_(*conditions))
        .order_by(*_popularity_order())
    )

    res = await db.execute(stmt.limit(120))
    candidates = list(res.scalars().all())

    if not candidates:
        # Фоллбэк через триграммное сходство pg_trgm, если пользователь сильно опечатался
        try:
            trgm_stmt = (
                select(Movie)
                .where(*base_conditions, *intent_conditions)
                .where(func.word_similarity(norm_q, title_expr) > 0.25)
            )
            trgm_res = await db.execute(trgm_stmt.limit(40))
            candidates = list(trgm_res.scalars().all())
        except Exception:
            candidates = []

    if not candidates and intent_conditions:
        # Текст не нашёлся, но фильтры есть — показываем страну/жанр.
        fallback_stmt = (
            select(Movie)
            .where(*base_conditions, *intent_conditions)
            .order_by(*_popularity_order())
            .limit(limit)
        )
        fallback_res = await db.execute(fallback_stmt)
        candidates = list(fallback_res.scalars().all())

    scored: list[tuple[float, int, Movie]] = []
    for m in candidates:
        hay_title = normalize_ru(f"{m.title_ru} {m.title_orig}")
        hay_people = normalize_ru(" ".join((m.directors or []) + (m.cast_members or [])))
        hay_desc = normalize_ru(
            " ".join([m.overview or "", " ".join(m.keywords or [])])
        )
        hay_all = f"{hay_title} {hay_people} {hay_desc}"

        if stems:
            matched_stems = sum(1 for st in stems if st in hay_all)
            stem_ratio = matched_stems / len(stems)
        else:
            matched_stems = 1 if norm_q in hay_all else 0
            stem_ratio = float(matched_stems)

        exact_bonus = 0.45 if norm_q in hay_title else (0.25 if norm_q in hay_people else 0.0)
        if exact_bonus == 0.0 and norm_q in hay_desc:
            exact_bonus = 0.18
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
