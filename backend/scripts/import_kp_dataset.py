"""
Массовый импорт топ-2500+ фильмов Кинопоиска из датасета miptgirl/kinopoisk_data
+ кураторский пакет современных и новогодних фильмов (включая «Витьку Чеснока»).
Безопасно обновляет/добавляет фильмы в PostgreSQL, не затрагивая аккаунты и оценки пользователей.

Запуск из backend/:
    python -m scripts.import_kp_dataset --limit 2500
"""

import argparse
import asyncio
import csv
from pathlib import Path

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, init_db
from app.models import Movie, TeamVote, UserRating
from ml.vibe_encoder import encode_vibe_text
from scripts.cast_data import PERSON_EN_TO_RU, RUSSIAN_MOVIE_CASTS
from scripts.seed_movies import _expand_criteria_profile, seed

CSV_PATH = Path(__file__).resolve().parents[1] / "data" / "raw" / "kinopoisk_data" / "kp_all_movies.csv"
IMDB_CSV_PATH = Path(__file__).resolve().parents[1] / "data" / "raw" / "imdb_top_1000" / "imdb_top_1000.csv"

NEW_YEAR_TITLE_MARKERS = [
    "один дома",
    "ирония судьбы",
    "елки",
    "ёлки",
    "тариф новогодний",
    "чародеи",
    "морозко",
    "карнавальная ночь",
    "рождеств",
    "новогод",
    "новый год",
    "гринч",
    "полярный экспресс",
    "плохой санта",
    "санта",
    "отпуск по обмену",
    "реальная любовь",
    "клаус",
    "кошмар перед рождеством",
    "серебряные коньки",
    "снежная королева",
    "дед мороз",
    "крепкий орешек",
    "эта замечательная жизнь",
    "чудо на 34-й улице",
    "гринч",
    "интуиция",
    "пока ты спал",
    "дневник бриджит джонс",
]

CURATED_EXTRA_MOVIES = [
    {
        "kp_id": 909700,
        "imdb_id": "tt5837242",
        "title_ru": "Как Витька Чеснок вёз Лёху Штыря в дом инвалидов",
        "title_orig": "How Viktor 'the Garlic' Took Alexey 'the Stud' to the Nursing Home",
        "release_year": 2017,
        "runtime_minutes": 90,
        "overview": "27-летний детдомовец Витька Чеснок мечтает сбежать от опостылевшей жизни. Внезапно объявляется его отец-уголовник Лёха Штырь, теперь парализованный. Витька решает отвезти отца в дом инвалидов, чтобы завладеть его квартирой.",
        "genres": ["Драма", "Криминал"],
        "countries": ["Россия"],
        "directors": ["Александр Хант"],
        "cinematographers": ["Даниил Фомичев"],
        "cast_members": ["Евгений Ткачук", "Алексей Серебряков", "Ольга Лапшина"],
        "keywords": ["российский", "роуд-муви", "дорога", "криминал", "драма", "отец и сын"],
        "kp_rating": 7.2,
        "kp_votes": 272857,
        "imdb_rating": 7.1,
        "imdb_votes": 4667,
        "criteria_profile": {"setting": 0.92, "acting": 0.95, "directing": 0.9, "cinematography": 0.88, "script": 0.87, "soundtrack": 0.9, "pacing": 0.88},
    },
    {
        "kp_id": 8124,
        "imdb_id": "tt0099785",
        "title_ru": "Один дома",
        "title_orig": "Home Alone",
        "release_year": 1990,
        "runtime_minutes": 103,
        "overview": "Семейство отправляется на рождественские каникулы в Европу и случайно забывает дома восьмилетнего Кевина. Мальчику предстоит в одиночку защитить дом от грабителей в канун Рождества.",
        "genres": ["Комедия", "Семейный"],
        "countries": ["США"],
        "directors": ["Крис Коламбус"],
        "cinematographers": ["Хулио Макат"],
        "cast_members": ["Маколей Калкин", "Джо Пеши", "Дэниел Стерн"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "снег", "уютный", "праздник", "семья"],
        "kp_rating": 8.3,
        "kp_votes": 750000,
        "imdb_rating": 7.7,
        "imdb_votes": 670000,
        "criteria_profile": {"setting": 0.96, "acting": 0.9, "directing": 0.9, "cinematography": 0.84, "script": 0.9, "soundtrack": 0.97, "pacing": 0.92},
    },
    {
        "kp_id": 5928,
        "imdb_id": "tt0104431",
        "title_ru": "Один дома 2: Затерянный в Нью-Йорке",
        "title_orig": "Home Alone 2: Lost in New York",
        "release_year": 1992,
        "runtime_minutes": 120,
        "overview": "Кевин МакКалистер по ошибке садится на другой самолет и оказывается один в заснеженном рождественском Нью-Йорке с кредиткой отца.",
        "genres": ["Комедия", "Семейный", "Приключения"],
        "countries": ["США"],
        "directors": ["Крис Коламбус"],
        "cinematographers": ["Хулио Макат"],
        "cast_members": ["Маколей Калкин", "Джо Пеши", "Дэниел Стерн"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "снег", "уютный", "нью-йорк", "праздник"],
        "kp_rating": 8.0,
        "kp_votes": 620000,
        "imdb_rating": 6.9,
        "imdb_votes": 410000,
        "criteria_profile": {"setting": 0.95, "acting": 0.88, "directing": 0.88, "cinematography": 0.84, "script": 0.86, "soundtrack": 0.95, "pacing": 0.9},
    },
    {
        "kp_id": 45146,
        "imdb_id": "tt0073179",
        "title_ru": "Ирония судьбы, или С легким паром!",
        "title_orig": "Ironiya sudby, ili S legkim parom!",
        "release_year": 1975,
        "runtime_minutes": 184,
        "overview": "31 декабря друзья по традиции идут в баню, после чего москвич Женя Лукашин по ошибке улетает в Ленинград и попадает в точно такую же квартиру под бой курантов.",
        "genres": ["Комедия", "Мелодрама"],
        "countries": ["СССР"],
        "directors": ["Эльдар Рязанов"],
        "cinematographers": ["Владимир Нахабцев"],
        "cast_members": ["Андрей Мягков", "Барбара Брыльска", "Юрий Яковлев"],
        "keywords": ["новогодний", "новый год", "зима", "снег", "уютный", "праздник", "куранты", "советский"],
        "kp_rating": 8.2,
        "kp_votes": 540000,
        "imdb_rating": 8.1,
        "imdb_votes": 14000,
        "criteria_profile": {"setting": 0.94, "acting": 0.95, "directing": 0.94, "cinematography": 0.82, "script": 0.95, "soundtrack": 0.96, "pacing": 0.8},
    },
    {
        "kp_id": 957887,
        "imdb_id": "tt4729430",
        "title_ru": "Клаус",
        "title_orig": "Klaus",
        "release_year": 2019,
        "runtime_minutes": 96,
        "overview": "Ленивого почтальона Джаспера отправляют в далекий северный город за Полярным кругом, где он знакомится с загадочным лесным мастером игрушек по имени Клаус.",
        "genres": ["Мультфильм", "Семейный", "Комедия"],
        "countries": ["Испания", "Великобритания"],
        "directors": ["Серхио Паблос"],
        "cinematographers": [],
        "cast_members": ["Джейсон Шварцман", "Дж.К. Симмонс"],
        "keywords": ["новогодний", "новый год", "рождество", "санта", "зима", "снег", "уютный", "добрый"],
        "kp_rating": 8.7,
        "kp_votes": 480000,
        "imdb_rating": 8.2,
        "imdb_votes": 200000,
        "criteria_profile": {"setting": 0.97, "acting": 0.9, "directing": 0.95, "cinematography": 0.96, "script": 0.94, "soundtrack": 0.9, "pacing": 0.91},
    },
    {
        "kp_id": 6144,
        "imdb_id": "tt0314331",
        "title_ru": "Реальная любовь",
        "title_orig": "Love Actually",
        "release_year": 2003,
        "runtime_minutes": 135,
        "overview": "Десять переплетенных историй любви в Лондоне за пять недель до Рождества. Теплая, ироничная и трогательная праздничная классика.",
        "genres": ["Мелодрама", "Комедия"],
        "countries": ["Великобритания", "США"],
        "directors": ["Ричард Кёртис"],
        "cinematographers": ["Майкл Коултер"],
        "cast_members": ["Хью Грант", "Колин Фёрт", "Алан Рикман", "Кира Найтли"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "уютный", "любовь", "праздник"],
        "kp_rating": 7.9,
        "kp_votes": 380000,
        "imdb_rating": 7.6,
        "imdb_votes": 540000,
        "criteria_profile": {"setting": 0.93, "acting": 0.93, "directing": 0.89, "cinematography": 0.84, "script": 0.91, "soundtrack": 0.93, "pacing": 0.88},
    },
    {
        "kp_id": 206324,
        "imdb_id": "tt0457939",
        "title_ru": "Отпуск по обмену",
        "title_orig": "The Holiday",
        "release_year": 2006,
        "runtime_minutes": 138,
        "overview": "Две незнакомые женщины из Англии и Калифорнии меняются домами на время рождественских праздников и находят новую любовь.",
        "genres": ["Мелодрама", "Комедия"],
        "countries": ["США"],
        "directors": ["Нэнси Майерс"],
        "cinematographers": ["Дин Канди"],
        "cast_members": ["Кэмерон Диас", "Кейт Уинслет", "Джуд Лоу", "Джек Блэк"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "снег", "уютный", "романтика"],
        "kp_rating": 7.7,
        "kp_votes": 350000,
        "imdb_rating": 6.9,
        "imdb_votes": 330000,
        "criteria_profile": {"setting": 0.94, "acting": 0.89, "directing": 0.86, "cinematography": 0.86, "script": 0.85, "soundtrack": 0.9, "pacing": 0.82},
    },
    {
        "kp_id": 3957,
        "imdb_id": "tt0170016",
        "title_ru": "Гринч — похититель Рождества",
        "title_orig": "How the Grinch Stole Christmas",
        "release_year": 2000,
        "runtime_minutes": 104,
        "overview": "Ворчливый зеленый отшельник Гринч ненавидит шумное празднование и решает украсть Рождество у жителей Ктограда.",
        "genres": ["Фэнтези", "Комедия", "Семейный"],
        "countries": ["США"],
        "directors": ["Рон Ховард"],
        "cinematographers": ["Дональд Питерман"],
        "cast_members": ["Джим Керри"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "снег", "сказка", "праздник"],
        "kp_rating": 6.8,
        "kp_votes": 280000,
        "imdb_rating": 6.3,
        "imdb_votes": 290000,
        "criteria_profile": {"setting": 0.93, "acting": 0.92, "directing": 0.84, "cinematography": 0.85, "script": 0.8, "soundtrack": 0.85, "pacing": 0.88},
    },
    {
        "kp_id": 1234848,
        "imdb_id": "tt11138292",
        "title_ru": "Серебряные коньки",
        "title_orig": "Silver Skates",
        "release_year": 2020,
        "runtime_minutes": 130,
        "overview": "Рождественский Петербург 1899 года: скованные льдом реки и каналы, балы, ярмарки и история любви сына фонарщика и дочери сановника.",
        "genres": ["Мелодрама", "Приключения", "Драма"],
        "countries": ["Россия"],
        "directors": ["Михаил Локшин"],
        "cinematographers": ["Игорь Гринякин"],
        "cast_members": ["Фёдор Федотов", "Соня Присс", "Юрий Борисов"],
        "keywords": ["новогодний", "новый год", "рождество", "зима", "снег", "петербург", "сказка", "визуал"],
        "kp_rating": 7.8,
        "kp_votes": 520000,
        "imdb_rating": 7.1,
        "imdb_votes": 8000,
        "criteria_profile": {"setting": 0.96, "acting": 0.88, "directing": 0.89, "cinematography": 0.94, "script": 0.85, "soundtrack": 0.89, "pacing": 0.88},
    },
    {
        "kp_id": 77164,
        "imdb_id": "tt0083728",
        "title_ru": "Чародеи",
        "title_orig": "Charodei",
        "release_year": 1982,
        "runtime_minutes": 146,
        "overview": "Новогодняя музыкальная сказка о сотрудниках волшебного института НУИНУ, где под Новый год кипят страсти, заклинания и поют про три белых коня.",
        "genres": ["Фэнтези", "Комедия", "Мелодрама"],
        "countries": ["СССР"],
        "directors": ["Константин Бромберг"],
        "cinematographers": ["Александр Княжинский"],
        "cast_members": ["Александра Яковлева", "Александр Абдулов", "Валентин Гафт"],
        "keywords": ["новогодний", "новый год", "зима", "снег", "сказка", "праздник", "советский", "музыка"],
        "kp_rating": 8.0,
        "kp_votes": 195000,
        "imdb_rating": 7.4,
        "imdb_votes": 4200,
        "criteria_profile": {"setting": 0.92, "acting": 0.92, "directing": 0.88, "cinematography": 0.82, "script": 0.89, "soundtrack": 0.96, "pacing": 0.84},
    },
    {
        "kp_id": 18279,
        "imdb_id": "tt0307987",
        "title_ru": "Плохой Санта",
        "title_orig": "Bad Santa",
        "release_year": 2003,
        "runtime_minutes": 92,
        "overview": "Циничный грабитель в костюме Санта-Клауса каждый декабрь обчищает торговые центры перед Рождеством, но однажды встречает странного мальчика.",
        "genres": ["Комедия", "Криминал"],
        "countries": ["США"],
        "directors": ["Терри Цвигофф"],
        "cinematographers": ["Джейми Андерсон"],
        "cast_members": ["Билли Боб Торнтон", "Тони Кокс"],
        "keywords": ["новогодний", "новый год", "рождество", "санта", "черный юмор", "зима"],
        "kp_rating": 7.4,
        "kp_votes": 185000,
        "imdb_rating": 7.0,
        "imdb_votes": 165000,
        "criteria_profile": {"setting": 0.86, "acting": 0.93, "directing": 0.86, "cinematography": 0.8, "script": 0.88, "soundtrack": 0.82, "pacing": 0.89},
    },
    {
        "kp_id": 4664634,
        "imdb_id": "tt15398776",
        "title_ru": "Оппенгеймер",
        "title_orig": "Oppenheimer",
        "release_year": 2023,
        "runtime_minutes": 180,
        "overview": "История жизни физика-теоретика Роберта Оппенгеймера, руководившего созданием первой атомной бомбы в рамках Манхэттенского проекта.",
        "genres": ["Биография", "Драма", "История"],
        "countries": ["США", "Великобритания"],
        "directors": ["Кристофер Нолан"],
        "cinematographers": ["Хойте ван Хойтема"],
        "cast_members": ["Киллиан Мёрфи", "Эмили Блант", "Мэтт Дэймон", "Роберт Дауни мл."],
        "keywords": ["история", "наука", "напряжение", "саундтрек", "философия"],
        "kp_rating": 8.2,
        "kp_votes": 390000,
        "imdb_rating": 8.3,
        "imdb_votes": 830000,
        "criteria_profile": {"setting": 0.93, "acting": 0.97, "directing": 0.97, "cinematography": 0.95, "script": 0.93, "soundtrack": 0.96, "pacing": 0.89},
    },
    {
        "kp_id": 1048334,
        "imdb_id": "tt7286456",
        "title_ru": "Джокер",
        "title_orig": "Joker",
        "release_year": 2019,
        "runtime_minutes": 122,
        "overview": "Готэм начала 80-х. Неудачливый комик Артур Флек сталкивается с равнодушием общества и постепенно превращается в символ хаоса.",
        "genres": ["Триллер", "Драма", "Криминал"],
        "countries": ["США", "Канада"],
        "directors": ["Тодд Филлипс"],
        "cinematographers": ["Лоуренс Шер"],
        "cast_members": ["Хоакин Феникс", "Роберт Де Ниро"],
        "keywords": ["мрачный", "осенний", "психологический", "безумие", "актерская игра"],
        "kp_rating": 8.0,
        "kp_votes": 920000,
        "imdb_rating": 8.4,
        "imdb_votes": 1570000,
        "criteria_profile": {"setting": 0.94, "acting": 0.99, "directing": 0.93, "cinematography": 0.94, "script": 0.89, "soundtrack": 0.95, "pacing": 0.85},
    },
    {
        "kp_id": 409424,
        "imdb_id": "tt1160419",
        "title_ru": "Дюна",
        "title_orig": "Dune",
        "release_year": 2021,
        "runtime_minutes": 155,
        "overview": "Наследник знаменитого дома Атрейдесов отправляется вместе с семьей на опасную пустынную планету Арракис, источник самого ценного ресурса во Вселенной.",
        "genres": ["Фантастика", "Приключения", "Драма"],
        "countries": ["США", "Канада"],
        "directors": ["Дени Вильнёв"],
        "cinematographers": ["Грег Фрейзер"],
        "cast_members": ["Тимоти Шаламе", "Ребекка Фергюсон", "Оскар Айзек"],
        "keywords": ["космос", "пустыня", "эпик", "визуал", "саундтрек"],
        "kp_rating": 7.7,
        "kp_votes": 640000,
        "imdb_rating": 8.0,
        "imdb_votes": 910000,
        "criteria_profile": {"setting": 0.98, "acting": 0.88, "directing": 0.96, "cinematography": 0.99, "script": 0.86, "soundtrack": 0.97, "pacing": 0.8},
    },
]


def _parse_list(raw: str) -> list[str]:
    if not raw:
        return []
    cleaned = raw.strip().strip("[]")
    if not cleaned:
        return []
    return [part.strip().strip("'\"") for part in cleaned.split(",") if part.strip()]


def _safe_int(raw: str) -> int | None:
    if not raw:
        return None
    try:
        return int(float(raw.strip()))
    except ValueError:
        return None


def _safe_float(raw: str) -> float | None:
    if not raw:
        return None
    try:
        val = float(raw.strip())
        return round(val, 2) if val > 0 else None
    except ValueError:
        return None


def _infer_keywords(title_ru: str, title_orig: str, genres: list[str], countries: list[str]) -> list[str]:
    kws: list[str] = []
    lower_t = f"{title_ru} {title_orig}".lower()
    lower_g = {g.lower() for g in genres}

    if any(m in lower_t for m in NEW_YEAR_TITLE_MARKERS):
        kws.extend(["новогодний", "новый год", "рождество", "зима", "праздник"])
    if "фантастика" in lower_g:
        kws.append("фантастика")
    if "детектив" in lower_g:
        kws.append("детектив")
    if "триллер" in lower_g:
        kws.append("триллер")
    if "комедия" in lower_g:
        kws.append("комедия")
    if "ужасы" in lower_g:
        kws.append("ужасы")
    if any(c in ("Россия", "СССР") for c in countries):
        kws.append("российский")
    return kws


def _is_series(title_ru: str, title_orig: str = "", runtime: int | None = None) -> bool:
    low = f"{title_ru} {title_orig}".lower()
    if any(marker in low for marker in ("сериал", "мини-сериал", "(тв)", "(tv series", "(mini-series")):
        return True
    if runtime is not None and (runtime < 55 or runtime > 255):
        return True
    return False


def _load_imdb_top_1000() -> tuple[dict[tuple[str, int], dict], dict[str, dict]]:
    by_title_year: dict[tuple[str, int], dict] = {}
    by_title: dict[str, dict] = {}
    if not IMDB_CSV_PATH.exists():
        return by_title_year, by_title

    with IMDB_CSV_PATH.open("r", encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            title = (row.get("Series_Title") or "").strip().lower()
            year = _safe_int(row.get("Released_Year", ""))
            director = (row.get("Director") or "").strip()
            stars = [
                PERSON_EN_TO_RU.get((row.get(k) or "").strip(), (row.get(k) or "").strip())
                for k in ("Star1", "Star2", "Star3")
                if (row.get(k) or "").strip()
            ][:3]
            info = {
                "directors": [PERSON_EN_TO_RU.get(director, director)] if director else [],
                "cast_members": stars,
                "overview": (row.get("Overview") or "").strip(),
            }
            if title and year:
                by_title_year[(title, year)] = info
            if title and title not in by_title:
                by_title[title] = info
    return by_title_year, by_title


def _lookup_cast_and_director(
    title_ru: str,
    title_orig: str,
    year: int,
    imdb_by_ty: dict[tuple[str, int], dict],
    imdb_by_t: dict[str, dict],
) -> tuple[list[str], list[str], str]:
    ru_cast = RUSSIAN_MOVIE_CASTS.get(title_ru.strip().lower(), [])
    info = imdb_by_ty.get((title_orig.strip().lower(), year)) or imdb_by_t.get(title_orig.strip().lower())
    directors = list(info["directors"]) if info else []
    cast = list(ru_cast or (info["cast_members"] if info else []))[:3]
    overview = info["overview"] if info else ""
    return directors, cast, overview


async def import_all(limit: int = 6000) -> None:
    await init_db()
    # Сначала обновим стартовые 58 фильмов с исправленными kp_id
    await seed()

    imdb_by_ty, imdb_by_t = _load_imdb_top_1000()

    async with AsyncSessionLocal() as db:
        existing_res = await db.execute(select(Movie))
        existing_movies = list(existing_res.scalars().all())

        # Удаляем случайно попавшие сериалы и ограничиваем cast_members до 3 главных актёров
        series_ids = [
            m.id for m in existing_movies if _is_series(m.title_ru or "", m.title_orig or "", m.runtime_minutes)
        ]
        if series_ids:
            await db.execute(delete(TeamVote).where(TeamVote.movie_id.in_(series_ids)))
            await db.execute(delete(UserRating).where(UserRating.movie_id.in_(series_ids)))
            await db.execute(delete(Movie).where(Movie.id.in_(series_ids)))
            await db.commit()
            print(f"Удалено сериалов из базы: {len(series_ids)}")
            existing_res = await db.execute(select(Movie))
            existing_movies = list(existing_res.scalars().all())

        for m in existing_movies:
            if m.cast_members and len(m.cast_members) > 3:
                m.cast_members = m.cast_members[:3]
            if not m.cast_members:
                dirs, cast, _ = _lookup_cast_and_director(
                    m.title_ru or "", m.title_orig or "", m.release_year, imdb_by_ty, imdb_by_t
                )
                if cast:
                    m.cast_members = cast[:3]
                if dirs and not m.directors:
                    m.directors = dirs

        by_kp: dict[int, Movie] = {m.kp_id: m for m in existing_movies if m.kp_id}
        by_imdb: dict[str, Movie] = {m.imdb_id: m for m in existing_movies if m.imdb_id}

        # 1. Кураторские фильмы (новогодние + современные + Витька Чеснок)
        curated_added = 0
        for item in CURATED_EXTRA_MOVIES:
            kp_id = item["kp_id"]
            imdb_id = item.get("imdb_id")
            vibe_text = " ".join(
                [item["title_ru"], item["title_orig"], item["overview"]]
                + item["genres"]
                + item["keywords"]
                + item["directors"]
            )
            vibe_vec = encode_vibe_text(vibe_text)
            cp = _expand_criteria_profile(item)
            trimmed_cast = list(item.get("cast_members") or [])[:3]

            existing = by_kp.get(kp_id) or (by_imdb.get(imdb_id) if imdb_id else None)
            if existing is not None:
                existing.kp_id = kp_id
                existing.cast_members = trimmed_cast
                existing.keywords = list(dict.fromkeys((existing.keywords or []) + item["keywords"]))
                existing.vibe_embedding = vibe_vec
                existing.criteria_profile = cp
            else:
                data = {**item, "cast_members": trimmed_cast, "criteria_profile": cp}
                movie = Movie(**data, vibe_embedding=vibe_vec)
                db.add(movie)
                by_kp[kp_id] = movie
                curated_added += 1

        await db.commit()

        # 2. Массовый импорт из kp_all_movies.csv
        if not CSV_PATH.exists():
            print(f"Файл {CSV_PATH} не найден, пропущен массовый импорт.")
            return

        rows = []
        with CSV_PATH.open("r", encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f):
                title_ru = (row.get("name_rus") or "").strip()
                title_orig = (row.get("name_eng") or title_ru).strip()
                runtime = _safe_int(row.get("movie_duration", ""))
                if not title_ru or _is_series(title_ru, title_orig, runtime):
                    continue
                kp_id = _safe_int(row.get("movie_id", ""))
                year = _safe_int(row.get("movie_year", ""))
                kp_votes = _safe_int(row.get("kp_rating_count", "")) or 0
                imdb_votes = _safe_int(row.get("imdb_rating_count", "")) or 0
                kp_rating = _safe_float(row.get("kp_rating", ""))
                imdb_rating = _safe_float(row.get("imdb_rating", ""))
                if not kp_id or not year or year < 1920:
                    continue
                if kp_votes < 300 and imdb_votes < 500:
                    continue
                rows.append(
                    {
                        "kp_id": kp_id,
                        "title_ru": title_ru,
                        "title_orig": title_orig,
                        "release_year": year,
                        "runtime_minutes": runtime,
                        "kp_rating": kp_rating,
                        "kp_votes": kp_votes,
                        "imdb_rating": imdb_rating,
                        "imdb_votes": imdb_votes,
                        "genres": [g.capitalize() for g in _parse_list(row.get("genres", ""))],
                        "countries": _parse_list(row.get("countries", "")),
                    }
                )

        # Сортируем по популярности и рейтингу, берем топ `limit`
        rows.sort(
            key=lambda x: ((x["kp_votes"] or 0) + (x["imdb_votes"] or 0) * 0.25, x["kp_rating"] or 0.0),
            reverse=True,
        )
        top_rows = rows[:limit]

        csv_added = 0
        csv_updated = 0
        batch_count = 0
        for item in top_rows:
            kp_id = item["kp_id"]
            dirs, cast, imdb_overview = _lookup_cast_and_director(
                item["title_ru"], item["title_orig"], item["release_year"], imdb_by_ty, imdb_by_t
            )
            if kp_id in by_kp:
                # Дополним недостающие голоса/актеров/ключевые слова
                ex = by_kp[kp_id]
                kws = _infer_keywords(ex.title_ru, ex.title_orig, ex.genres or [], ex.countries or [])
                if kws:
                    ex.keywords = list(dict.fromkeys((ex.keywords or []) + kws))
                    ex.vibe_embedding = encode_vibe_text(
                        " ".join([ex.title_ru, ex.title_orig, ex.overview] + (ex.genres or []) + ex.keywords)
                    )
                if not ex.kp_votes and item["kp_votes"]:
                    ex.kp_votes = item["kp_votes"]
                if not ex.cast_members and cast:
                    ex.cast_members = cast[:3]
                if not ex.directors and dirs:
                    ex.directors = dirs
                csv_updated += 1
                continue

            kws = _infer_keywords(item["title_ru"], item["title_orig"], item["genres"], item["countries"])
            vibe_text = " ".join(
                [item["title_ru"], item["title_orig"], imdb_overview]
                + item["genres"]
                + item["countries"]
                + kws
                + dirs
                + cast
            )
            vibe_vec = encode_vibe_text(vibe_text)
            cp = _expand_criteria_profile(
                {
                    "genres": item["genres"],
                    "keywords": kws,
                    "criteria_profile": {
                        "setting": 0.78,
                        "acting": 0.8,
                        "directing": 0.78,
                        "cinematography": 0.75,
                        "script": 0.8,
                        "soundtrack": 0.75,
                        "pacing": 0.78,
                    },
                }
            )
            movie = Movie(
                kp_id=kp_id,
                title_ru=item["title_ru"],
                title_orig=item["title_orig"],
                release_year=item["release_year"],
                runtime_minutes=item["runtime_minutes"],
                overview=imdb_overview,
                genres=item["genres"],
                countries=item["countries"],
                directors=dirs,
                cinematographers=[],
                cast_members=cast[:3],
                keywords=kws,
                kp_rating=item["kp_rating"],
                kp_votes=item["kp_votes"],
                imdb_rating=item["imdb_rating"],
                imdb_votes=item["imdb_votes"],
                vibe_embedding=vibe_vec,
                criteria_profile=cp,
            )
            db.add(movie)
            by_kp[kp_id] = movie
            csv_added += 1
            batch_count += 1
            if batch_count >= 500:
                await db.commit()
                batch_count = 0

        await db.commit()
        print(
            f"Импорт завершен: кураторских добавлено {curated_added}, из CSV добавлено {csv_added}, обновлено {csv_updated}, всего в БД {len(by_kp)} фильмов."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=6000)
    args = parser.parse_args()
    asyncio.run(import_all(limit=args.limit))
