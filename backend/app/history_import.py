"""
Импорт истории просмотров и оценок из CSV.

Поддерживаются выгрузки Кинопоиска, IMDb и Letterboxd, а также простой
свой формат. Строки сопоставляются с фильмами базы по внешним id, затем по
нормализованному названию и году, затем по нечёткому сходству названий.

Импорт не создаёт фильмы: если фильма нет в базе, строка попадает в
`not_found`. Это осознанно — иначе случайный CSV засорил бы каталог.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import get_close_matches

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Movie, UserRating
from app.schemas import (
    HistoryImportMissOut,
    HistoryImportPreviewItemOut,
    HistoryImportResultOut,
)
from app.search_utils import normalize_ru
from ml.movielens import title_key

MAX_IMPORT_ROWS = 1000
MAX_IMPORT_CONTENT = 2_000_000
MAX_PREVIEW_ITEMS = 100
MAX_MISS_ITEMS = 100
MAX_ERROR_ITEMS = 50

VALID_STATUSES = {"watched", "watchlist", "not_watched"}

# Алиасы колонок: русские и английские выгрузки, а также простой свой CSV.
COLUMN_ALIASES: dict[str, set[str]] = {
    "title": {
        "title",
        "name",
        "movie",
        "film",
        "название",
        "фильм",
        "наименование",
        "title ru",
        "title orig",
    },
    "year": {"year", "release year", "год", "год выхода", "дата выхода"},
    "imdb": {"imdb", "imdb id", "imdbid", "const", "imdb const"},
    "kp": {"kp", "kp id", "kinopoisk", "kinopoisk id", "кинопоиск", "кинопоиск id"},
    "tmdb": {"tmdb", "tmdb id"},
    "score": {
        "score",
        "rating",
        "user rating",
        "your rating",
        "оценка",
        "рейтинг",
        "оценка пользователя",
        "моя оценка",
    },
    "verdict": {"verdict", "like", "отношение", "мнение", "вердикт"},
    "status": {"status", "state", "list", "watched", "статус", "список"},
}

WATCHED_VALUES = {
    "watched",
    "просмотрен",
    "просмотрено",
    "смотрел",
    "смотрела",
    "видел",
    "1",
    "true",
    "да",
    "yes",
}
WATCHLIST_VALUES = {
    "watchlist",
    "буду смотреть",
    "хочу посмотреть",
    "в планах",
    "хочу",
    "2",
}
NOT_WATCHED_VALUES = {
    "not watched",
    "not_watched",
    "не смотрел",
    "не просмотрено",
    "0",
    "false",
    "нет",
    "no",
}
LIKE_VALUES = {"like", "лайк", "нравится", "понравился", "1", "true", "да"}
DISLIKE_VALUES = {"dislike", "дизлайк", "не нравится", "не понравился", "0", "false", "нет"}


@dataclass
class ImportRow:
    line: int
    title: str
    year: int | None
    imdb_id: str | None
    kp_id: int | None
    tmdb_id: int | None
    status: str
    score: float | None
    verdict: str | None


@dataclass
class MovieIndex:
    """Лёгкий индекс фильмов для сопоставления без запроса на каждую строку."""

    by_imdb: dict[str, int] = field(default_factory=dict)
    by_kp: dict[int, int] = field(default_factory=dict)
    by_tmdb: dict[int, int] = field(default_factory=dict)
    by_title_year: dict[tuple[str, int | None], list[int]] = field(
        default_factory=lambda: defaultdict(list)
    )
    by_title: dict[str, list[tuple[int | None, int]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    by_initial: dict[str, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )
    meta: dict[int, tuple[str, int]] = field(default_factory=dict)
    _keys_cache: list[str] | None = field(default=None, repr=False)

    @property
    def title_keys(self) -> list[str]:
        if self._keys_cache is None:
            self._keys_cache = list(self.by_title.keys())
        return self._keys_cache

    def match(self, row: ImportRow, *, allow_fuzzy: bool = True) -> tuple[int | None, str]:
        if row.imdb_id:
            movie_id = self.by_imdb.get(normalize_imdb_id(row.imdb_id))
            if movie_id is not None:
                return movie_id, "imdb"
        if row.kp_id is not None:
            movie_id = self.by_kp.get(row.kp_id)
            if movie_id is not None:
                return movie_id, "kp"
        if row.tmdb_id is not None:
            movie_id = self.by_tmdb.get(row.tmdb_id)
            if movie_id is not None:
                return movie_id, "tmdb"

        if not row.title:
            return None, "нет названия"

        key, parsed_year = title_key(row.title, row.year)
        year = row.year if row.year is not None else parsed_year
        if not key:
            return None, "пустое название"

        if year is not None:
            exact = self.by_title_year.get((key, year))
            if exact:
                return exact[0], "title_year"
            for delta in (-1, 1):
                near = self.by_title_year.get((key, year + delta))
                if near:
                    return near[0], "title_year_near"

        same_title = self.by_title.get(key)
        if same_title:
            if year is None:
                return same_title[0][1], "title"
            best_year, best_id = min(
                same_title,
                key=lambda item: abs((item[0] if item[0] is not None else year) - year),
            )
            if best_year is None or abs(best_year - year) <= 2:
                return best_id, "title_near"

        # Нечёткое совпадение: полезно для опечаток и другого написания.
        # Сравниваем только названия с той же первой буквой, чтобы импорт
        # большого файла не превращался в перебор всей базы.
        if allow_fuzzy and len(key) >= 4:
            candidates = self.by_initial.get(key[:1], [])
            for candidate in get_close_matches(key, candidates, n=5, cutoff=0.9):
                options = self.by_title.get(candidate) or []
                if year is not None:
                    for cand_year, movie_id in options:
                        if cand_year is not None and abs(cand_year - year) <= 2:
                            return movie_id, "fuzzy_title"
                elif options:
                    return options[0][1], "fuzzy_title"

        return None, "не найден"


def normalize_imdb_id(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    if not value:
        return ""
    if value.isdigit():
        return f"tt{int(value):07d}"
    if not value.startswith("tt") and value[1:].isdigit():
        return f"tt{value[1:]}"
    return value


def _norm_header(value: str) -> str:
    cleaned = (value or "").strip().lower().replace("\ufeff", "")
    cleaned = cleaned.replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _detect_delimiter(text: str) -> str:
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    counts = {delimiter: first_line.count(delimiter) for delimiter in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _resolve_columns(header: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for key, aliases in COLUMN_ALIASES.items():
        for index, name in enumerate(header):
            if name in aliases:
                mapping[key] = index
                break
    return mapping


def _cell(raw: list[str], index: int | None) -> str:
    if index is None or index >= len(raw):
        return ""
    return (raw[index] or "").strip()


def _parse_year(value: str) -> int | None:
    match = re.search(r"\d{4}", value or "")
    if not match:
        return None
    year = int(match.group(0))
    return year if 1880 <= year <= 2100 else None


def _parse_id(value: str) -> int | None:
    match = re.search(r"\d+", value or "")
    if not match:
        return None
    return int(match.group(0))


def _parse_score(value: str) -> float | None:
    match = re.search(r"[-+]?\d+(?:[.,]\d+)?", value or "")
    if not match:
        return None
    try:
        score = float(match.group(0).replace(",", "."))
    except ValueError:
        return None
    if not 0.5 <= score <= 10.0:
        return None
    return round(score, 2)


def _parse_status(value: str) -> str | None:
    normalized = normalize_ru(value)
    if not normalized:
        return None
    if normalized in WATCHED_VALUES:
        return "watched"
    if normalized in WATCHLIST_VALUES:
        return "watchlist"
    if normalized in NOT_WATCHED_VALUES:
        return "not_watched"
    if "просмотр" in normalized or "смотрел" in normalized or "watched" in normalized:
        return "watched"
    if "план" in normalized or "watchlist" in normalized or "хочу" in normalized:
        return "watchlist"
    return None


def _parse_verdict(value: str) -> str | None:
    normalized = normalize_ru(value)
    if normalized in LIKE_VALUES:
        return "like"
    if normalized in DISLIKE_VALUES:
        return "dislike"
    return None


def parse_history_csv(content: str) -> tuple[list[ImportRow], list[str]]:
    """Разбирает CSV и возвращает строки и некритичные ошибки по строкам."""
    text = (content or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("Файл пустой")
    if len(text) > MAX_IMPORT_CONTENT:
        raise ValueError("Файл слишком большой (максимум 2 МБ)")

    delimiter = _detect_delimiter(text)
    try:
        raw_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error as exc:
        raise ValueError(f"Не удалось разобрать CSV: {exc}") from exc
    if not raw_rows:
        raise ValueError("Файл пустой")

    header = [_norm_header(cell) for cell in raw_rows[0]]
    columns = _resolve_columns(header)
    has_title = "title" in columns
    has_ids = any(key in columns for key in ("imdb", "kp", "tmdb"))
    if not has_title and not has_ids:
        raise ValueError(
            "Не найдены колонки названия или id. Нужна хотя бы одна из: "
            "title/name/название, imdb_id, kp_id, tmdb_id."
        )

    # Letterboxd хранит оценку в звёздах 0.5–5, а не в 1–10.
    letterboxd_scale = any("letterboxd" in name for name in header)

    rows: list[ImportRow] = []
    errors: list[str] = []
    for line_number, raw in enumerate(raw_rows[1:], start=2):
        if not any((cell or "").strip() for cell in raw):
            continue
        if len(rows) >= MAX_IMPORT_ROWS:
            errors.append(
                f"Обработаны первые {MAX_IMPORT_ROWS} строк — остальные пропущены."
            )
            break

        title = _cell(raw, columns.get("title"))
        imdb_id = _cell(raw, columns.get("imdb")) or None
        kp_id = _parse_id(_cell(raw, columns.get("kp")))
        tmdb_id = _parse_id(_cell(raw, columns.get("tmdb")))
        year = _parse_year(_cell(raw, columns.get("year")))
        if not title and not imdb_id and kp_id is None and tmdb_id is None:
            errors.append(f"Строка {line_number}: нет названия или id — пропущена.")
            continue

        status = _parse_status(_cell(raw, columns.get("status"))) or "watched"
        if status not in VALID_STATUSES:
            status = "watched"

        score = _parse_score(_cell(raw, columns.get("score")))
        if letterboxd_scale and score is not None and score <= 5.0:
            score = round(score * 2.0, 2)
        if status != "watched":
            score = None

        verdict = _parse_verdict(_cell(raw, columns.get("verdict")))
        if status != "watched":
            verdict = None

        rows.append(
            ImportRow(
                line=line_number,
                title=title,
                year=year,
                imdb_id=imdb_id,
                kp_id=kp_id,
                tmdb_id=tmdb_id,
                status=status,
                score=score,
                verdict=verdict,
            )
        )

    if not rows:
        detail = "В файле нет строк с данными."
        if errors:
            detail = f"{detail} {errors[0]}"
        raise ValueError(detail)

    return rows, errors


async def load_movie_index(db: AsyncSession) -> MovieIndex:
    res = await db.execute(
        select(
            Movie.id,
            Movie.title_ru,
            Movie.title_orig,
            Movie.release_year,
            Movie.imdb_id,
            Movie.kp_id,
            Movie.tmdb_id,
        )
    )
    index = MovieIndex()
    seen_keys: set[str] = set()
    for movie_id, title_ru, title_orig, release_year, imdb_id, kp_id, tmdb_id in res.all():
        index.meta[movie_id] = (title_ru, release_year)
        if imdb_id:
            index.by_imdb.setdefault(normalize_imdb_id(imdb_id), movie_id)
        if kp_id is not None:
            index.by_kp.setdefault(int(kp_id), movie_id)
        if tmdb_id is not None:
            index.by_tmdb.setdefault(int(tmdb_id), movie_id)

        for title in (title_ru, title_orig):
            if not title:
                continue
            key, parsed_year = title_key(title, release_year)
            if not key:
                continue
            year = parsed_year if parsed_year is not None else release_year
            bucket = index.by_title_year[(key, year)]
            if movie_id not in bucket:
                bucket.append(movie_id)
            options = index.by_title[key]
            if all(existing_id != movie_id for _, existing_id in options):
                options.append((year, movie_id))
            if key not in seen_keys:
                seen_keys.add(key)
                index.by_initial[key[:1]].append(key)
    return index


def _apply_import_values(rating: UserRating, row: ImportRow) -> None:
    rating.status = row.status
    if row.status != "watched":
        rating.quick_verdict = None
        rating.score = None
        rating.liked_criteria = []
        rating.disliked_criteria = []
        return

    # Не затираем уже сохранённую оценку, если в CSV указан только факт
    # просмотра. Обновляем поля лишь тогда, когда строка несёт сигнал вкуса.
    if row.score is not None:
        rating.score = row.score
        rating.quick_verdict = (
            row.verdict
            if row.verdict is not None
            else ("like" if row.score >= 6.5 else "dislike")
        )
    elif row.verdict is not None:
        rating.quick_verdict = row.verdict


async def import_history(
    db: AsyncSession,
    user_id: int,
    content: str,
    *,
    dry_run: bool = False,
) -> HistoryImportResultOut:
    rows, errors = parse_history_csv(content)
    index = await load_movie_index(db)

    existing_res = await db.execute(
        select(UserRating).where(UserRating.user_id == user_id)
    )
    existing = {rating.movie_id: rating for rating in existing_res.scalars().all()}

    imported = 0
    updated = 0
    skipped = 0
    not_found_count = 0
    not_found: list[HistoryImportMissOut] = []
    preview: list[HistoryImportPreviewItemOut] = []
    seen_movie_ids: set[int] = set()
    # Нечёткое сравнение дорогое: ограничиваем его небольшой квотой, чтобы
    # файл с сотнями незнакомых названий не подвешивал запрос.
    fuzzy_budget = 200

    for row in rows:
        allow_fuzzy = fuzzy_budget > 0
        movie_id, match_kind = index.match(row, allow_fuzzy=allow_fuzzy)
        if allow_fuzzy and (match_kind == "fuzzy_title" or movie_id is None):
            fuzzy_budget -= 1
        if movie_id is None:
            not_found_count += 1
            if len(not_found) < MAX_MISS_ITEMS:
                not_found.append(
                    HistoryImportMissOut(
                        line=row.line,
                        title=row.title or "(без названия)",
                        year=row.year,
                        reason=match_kind,
                    )
                )
            if len(preview) < MAX_PREVIEW_ITEMS:
                preview.append(
                    HistoryImportPreviewItemOut(
                        line=row.line,
                        title=row.title or "(без названия)",
                        year=row.year,
                        status=row.status,
                        score=row.score,
                        verdict=row.verdict,
                        action="skip",
                        match="none",
                    )
                )
            continue

        if movie_id in seen_movie_ids:
            skipped += 1
            continue
        seen_movie_ids.add(movie_id)

        rating = existing.get(movie_id)
        action = "update" if rating is not None else "create"
        if action == "update":
            updated += 1
        else:
            imported += 1

        if len(preview) < MAX_PREVIEW_ITEMS:
            movie_title, movie_year = index.meta.get(movie_id, (None, None))
            preview.append(
                HistoryImportPreviewItemOut(
                    line=row.line,
                    title=row.title or "(без названия)",
                    year=row.year,
                    movie_id=movie_id,
                    matched_title=movie_title,
                    matched_year=movie_year,
                    status=row.status,
                    score=row.score,
                    verdict=row.verdict,
                    action=action,
                    match=match_kind,
                )
            )

        if dry_run:
            continue

        if rating is None:
            rating = UserRating(
                user_id=user_id,
                movie_id=movie_id,
                status=row.status,
                quick_verdict=None,
                score=None,
                liked_criteria=[],
                disliked_criteria=[],
            )
            db.add(rating)
            existing[movie_id] = rating
        _apply_import_values(rating, row)

    if not dry_run and (imported or updated):
        await db.commit()
        # Новые оценки должны сразу попасть в вектор вкуса и персональный ранкер.
        from ml.recommender import clear_user_vector_cache

        clear_user_vector_cache()
    elif not dry_run:
        await db.rollback()

    return HistoryImportResultOut(
        dry_run=dry_run,
        total=len(rows),
        imported=imported,
        updated=updated,
        skipped=skipped,
        not_found_count=not_found_count,
        not_found=not_found,
        errors=errors[:MAX_ERROR_ITEMS],
        preview=preview,
    )
