"""
Telegram-бот «УжеВидел».

Запуск (отдельный процесс, рядом с API):

    cd backend
    python -m scripts.telegram_bot

Бот работает через Bot API по long polling (`getUpdates`), поэтому ему не
нужен публичный HTTPS и вебхуки. Он использует ту же PostgreSQL и ML-модель,
что и API, но аккаунты у бота собственные: каждый чат — отдельный
пользователь со своими оценками, вкусом и подпиской. Привязки к сайту нет.

Основное управление — кнопки. Бот присылает карточку фильма с постером,
названием, рейтингами, жанрами, режиссёром, актёрами и описанием. Под
карточкой — «Нравится», «Не зашло», «Оценить цифрами», «Позже»,
«Не видел» и «Дальше». Команды оставлены для совместимости:

    /start — знакомство и меню;
    /recommend [вайб] — персональная рекомендация (нужна подписка);
    /random — случайный неоценённый фильм (бесплатно);
    /rate 8 Название — поставить оценку 1–10;
    /status — оценки и подписка;
    /subscribe КОД — активировать код подписки;
    /help — справка.
"""

from __future__ import annotations

import asyncio
import html
import logging
import sys
from datetime import timezone

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal, init_db
from app.models import Movie, User, UserRating
from app.rate_limit import AttemptLimit, enforce_attempt_limits
from app.search_utils import fuzzy_search_movies
from app.subscription_activation import (
    CodeAlreadyActivated,
    CodeNotFound,
    activate_subscription,
)
from app.subscriptions import is_active, remaining_seconds
from app.telegram import bot_configured, bot_username
from app.telegram_accounts import get_or_create_account
from app.telegram_api import (
    TelegramAPI,
    TelegramAPIError,
    install_dns_override,
    redact_telegram_error,
)

logger = logging.getLogger("ujevidel.telegram")

POLL_TIMEOUT = 30
MAX_MESSAGE_LEN = 4000
RECOMMEND_LIMIT = 5


def _redact(text: str) -> str:
    """Убирает токен бота из сообщений об ошибках и логов."""
    return redact_telegram_error(text)


COMMANDS = [
    {"command": "start", "description": "Меню и знакомство"},
    {"command": "random", "description": "Случайный фильм"},
    {"command": "recommend", "description": "Подборка по вкусу (подписка)"},
    {"command": "status", "description": "Оценки и подписка"},
    {"command": "subscribe", "description": "Активировать код подписки"},
    {"command": "help", "description": "Справка"},
]

MENU_RANDOM = "🎬 Оценивать"
MENU_RECOMMEND = "✨ Рекомендации"
MENU_STATUS = "📊 Статус"
MENU_SUBSCRIBE = "💳 Подписка"
MENU_HELP = "❓ Помощь"

MAIN_MENU = {
    "keyboard": [
        [{"text": MENU_RANDOM}, {"text": MENU_RECOMMEND}],
        [{"text": MENU_STATUS}, {"text": MENU_SUBSCRIBE}],
        [{"text": MENU_HELP}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

# Очередь рекомендаций и режим текущей карточки — на процесс бота. Если бот
# перезапустится, пользователь просто получит следующую случайную карточку.
RECO_QUEUES: dict[int, list[tuple[int, list[str]]]] = {}
CARD_MODES: dict[int, str] = {}

HELP_TEXT = (
    "<b>Что умеет бот</b>\n\n"
    f"{MENU_RANDOM} — карточка фильма с постером, рейтингами и описанием. "
    "Ставьте лайк/дизлайк или переключайтесь на оценку цифрами.\n"
    f"{MENU_RECOMMEND} — персональная подборка по вкусу. Нужна подписка.\n"
    f"{MENU_STATUS} — сколько оценок и что с подпиской.\n"
    f"{MENU_SUBSCRIBE} — активация кода подписки.\n"
    f"{MENU_HELP} — эта справка.\n\n"
    "Можно и командами: /random, /recommend, /rate 8 Название, /status, "
    "/subscribe UJ-XXXX-XXXX-XXXX.\n\n"
    "У бота отдельный аккаунт: оценки, вкус и подписка хранятся здесь и не "
    "связаны с сайтом. Чтобы подбор стал точным, оцените 5–10 фильмов."
)


def _parse_command(text: str) -> tuple[str, str]:
    """`/recommend@bot мрачный` → (`recommend`, `мрачный`)."""
    text = (text or "").strip()
    if not text.startswith("/"):
        return "", ""
    head, _, rest = text.partition(" ")
    command = head[1:].split("@", 1)[0].strip().lower()
    return command, rest.strip()


def _parse_rate_args(args: str) -> tuple[float, str] | None:
    """
    `8 Матрица` → (8.0, "Матрица").

    Принимает `8`, `8.5`, `8,5` и `8/10`. Оценка вне 1–10 или пустое
    название считаются ошибкой ввода.
    """
    score_raw, _, title = (args or "").strip().partition(" ")
    title = title.strip()
    if not title:
        return None

    score_text = score_raw.replace(",", ".")
    if score_text.endswith("/10"):
        score_text = score_text[:-3]
    try:
        score = float(score_text)
    except ValueError:
        return None
    if not 1.0 <= score <= 10.0:
        return None
    return score, title


def _format_remaining(seconds: int) -> str:
    if seconds <= 0:
        return "—"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days} д {hours} ч"
    if hours:
        return f"{hours} ч {minutes} мин"
    return f"{max(1, minutes)} мин"


def _format_subscription(user: User) -> str:
    if is_active(user.subscription_until):
        until = user.subscription_until
        if until is not None:
            until = until.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
        left = _format_remaining(remaining_seconds(user.subscription_until))
        return f"Подписка активна до <b>{until}</b> (осталось {left})."
    return (
        "Подписка не активна. Персональный подбор работает по коду активации: "
        f"нажмите «{MENU_SUBSCRIBE}»."
    )


def _movie_title(movie: Movie) -> str:
    return movie.title_ru or movie.title_orig or "Без названия"


def _format_movie(
    movie: Movie,
    index: int | None = None,
    reasons: list[str] | None = None,
) -> str:
    title = html.escape(_movie_title(movie))
    prefix = f"{index}. " if index is not None else ""
    lines = [f"<b>{prefix}{title}</b> ({movie.release_year})"]

    original = (movie.title_orig or "").strip()
    if original and original != (movie.title_ru or "").strip():
        lines.append(f"<i>{html.escape(original)}</i>")

    facts: list[str] = []
    if movie.kp_rating:
        facts.append(f"КП {movie.kp_rating:.1f}")
    if movie.imdb_rating:
        facts.append(f"IMDb {movie.imdb_rating:.1f}")
    if movie.runtime_minutes:
        facts.append(f"{movie.runtime_minutes} мин")
    if facts:
        lines.append(" · ".join(facts))

    genres = ", ".join((movie.genres or [])[:3])
    if genres:
        lines.append(html.escape(genres))

    if reasons:
        lines.extend(f"• {html.escape(reason)}" for reason in reasons[:2])
    return "\n".join(lines)


def _poster_url(movie: Movie) -> str | None:
    """Постер из базы, иначе публичный fallback Кинопоиска по kp_id."""
    if movie.poster_url:
        return movie.poster_url
    if movie.kp_id:
        return (
            "https://kinopoiskapiunofficial.tech/images/posters/kp/"
            f"{movie.kp_id}.jpg"
        )
    return None


def _assemble_caption(
    movie: Movie,
    reasons: list[str] | None,
    overview_limit: int,
) -> str:
    title = html.escape(_movie_title(movie))
    lines = [f"<b>{title}</b> ({movie.release_year})"]

    original = (movie.title_orig or "").strip()
    if original and original != (movie.title_ru or "").strip():
        lines.append(f"<i>{html.escape(original)}</i>")

    facts: list[str] = []
    if movie.kp_rating:
        facts.append(f"КП {movie.kp_rating:.1f}")
    if movie.imdb_rating:
        facts.append(f"IMDb {movie.imdb_rating:.1f}")
    if movie.runtime_minutes:
        facts.append(f"{movie.runtime_minutes} мин")
    if facts:
        lines.append(" · ".join(facts))

    countries = ", ".join((movie.countries or [])[:3])
    if countries:
        lines.append(html.escape(countries))

    genres = ", ".join((movie.genres or [])[:3])
    if genres:
        lines.append(html.escape(genres))

    directors = ", ".join((movie.directors or [])[:2])
    if directors:
        lines.append(f"🎬 Режиссёр: {html.escape(directors)}")

    cinematographers = ", ".join((movie.cinematographers or [])[:2])
    if cinematographers:
        lines.append(f"🎥 Оператор: {html.escape(cinematographers)}")

    cast = ", ".join((movie.cast_members or [])[:4])
    if cast:
        lines.append(f"🎭 В ролях: {html.escape(cast)}")

    overview = (movie.overview or "").strip()
    if overview and overview_limit > 0:
        if len(overview) > overview_limit:
            overview = overview[: overview_limit - 1].rstrip() + "…"
        lines.append("")
        lines.append(html.escape(overview))

    if reasons:
        lines.append("")
        lines.append("<b>Почему вам:</b>")
        lines.extend(f"• {html.escape(reason)}" for reason in reasons[:2])

    return "\n".join(lines)


def _format_movie_caption(
    movie: Movie, reasons: list[str] | None = None
) -> str:
    """Подпись к фото: почти всё, что есть в карточке на сайте."""
    for limit in (420, 280, 160, 0):
        caption = _assemble_caption(movie, reasons, limit)
        if len(caption) <= 1000:
            return caption
    # Совсем крайний случай: короткая карточка без длинных полей.
    return _assemble_caption(movie, None, 0)[:1000]


def _card_keyboard(movie_id: int) -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "👍 Нравится", "callback_data": f"v:{movie_id}:like"},
                {"text": "👎 Не зашло", "callback_data": f"v:{movie_id}:dislike"},
            ],
            [
                {
                    "text": "🔢 Оценить цифрами",
                    "callback_data": f"n:{movie_id}",
                }
            ],
            [
                {
                    "text": "🕒 Позже",
                    "callback_data": f"s:{movie_id}:watchlist",
                },
                {
                    "text": "🙈 Не видел",
                    "callback_data": f"s:{movie_id}:not_watched",
                },
            ],
            [{"text": "⏭ Дальше", "callback_data": "next"}],
        ]
    }


def _numeric_keyboard(movie_id: int) -> dict:
    rows = [
        [
            {"text": str(n), "callback_data": f"sc:{movie_id}:{n}"}
            for n in range(start, start + 5)
        ]
        for start in (1, 6)
    ]
    rows.append(
        [{"text": "↩️ Назад", "callback_data": f"c:{movie_id}"}]
    )
    return {"inline_keyboard": rows}


async def _send_movie_card(
    api: TelegramAPI,
    chat_id: int,
    movie: Movie,
    *,
    reasons: list[str] | None = None,
    mode: str = "random",
) -> None:
    """Отправляет карточку фильма с кнопками; при сбое фото — текстом."""
    CARD_MODES[chat_id] = mode
    caption = _format_movie_caption(movie, reasons)
    keyboard = _card_keyboard(movie.id)
    poster = _poster_url(movie)
    if poster:
        try:
            await api.send_photo(
                chat_id, poster, caption=caption, reply_markup=keyboard
            )
            return
        except TelegramAPIError as exc:
            logger.warning(
                "sendPhoto не удался, отправляю текстом: %s",
                _redact(str(exc)),
            )
    await api.send_message(chat_id, caption, reply_markup=keyboard)


async def _random_movie_for(db: AsyncSession, user_id: int) -> Movie | None:
    rated = select(UserRating.movie_id).where(UserRating.user_id == user_id)
    return (
        await db.execute(
            select(Movie)
            .where(Movie.id.notin_(rated))
            .order_by(func.random())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _send_next_movie(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    sender: dict,
    *,
    force_random: bool = False,
) -> None:
    if not force_random and CARD_MODES.get(chat_id) == "reco":
        queue = RECO_QUEUES.get(chat_id) or []
        while queue:
            movie_id, reasons = queue.pop(0)
            async with AsyncSessionLocal() as db:
                movie = await db.get(Movie, movie_id)
            if movie is not None:
                await _send_movie_card(
                    api,
                    chat_id,
                    movie,
                    reasons=reasons,
                    mode="reco",
                )
                return
        CARD_MODES.pop(chat_id, None)

    user = await _ensure_account(telegram_id, sender)
    async with AsyncSessionLocal() as db:
        movie = await _random_movie_for(db, user.id)

    if movie is None:
        await _send(
            api,
            chat_id,
            "В базе не осталось фильмов, которые вы ещё не оценивали. "
            f"Загляните в {MENU_RECOMMEND} — там подборка по вкусу.",
        )
        return

    await _send_movie_card(api, chat_id, movie, mode="random")


async def _upsert_rating(
    db: AsyncSession,
    user: User,
    movie: Movie,
    *,
    status: str = "watched",
    quick_verdict: str | None = None,
    score: float | None = None,
) -> int:
    """Создаёт или обновляет оценку и возвращает общее число оценок."""
    rating = (
        await db.execute(
            select(UserRating).where(
                UserRating.user_id == user.id,
                UserRating.movie_id == movie.id,
            )
        )
    ).scalar_one_or_none()

    if rating is None:
        rating = UserRating(
            user_id=user.id,
            movie_id=movie.id,
            liked_criteria=[],
            disliked_criteria=[],
        )
        db.add(rating)

    rating.status = status
    rating.quick_verdict = quick_verdict
    rating.score = score
    await db.commit()
    return await _ratings_count(db, user.id)


def _rating_answer(
    movie: Movie,
    *,
    score: float | None = None,
    verdict: str | None = None,
    status: str = "watched",
) -> str:
    title = html.escape(_movie_title(movie))
    if status == "watchlist":
        return f"🕒 «{title}» добавлен в «Буду смотреть»"
    if status == "not_watched":
        return f"🙈 Отмечено: ещё не смотрел «{title}»"
    if score is not None:
        return f"✅ {score:g}/10 — записали"
    if verdict == "like":
        return "👍 Записали: понравился"
    return "👎 Записали: не зашло"


def _chunks(text: str) -> list[str]:
    """Telegram ограничивает сообщение 4096 символами."""
    if len(text) <= MAX_MESSAGE_LEN:
        return [text]
    chunks: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) > MAX_MESSAGE_LEN and current:
            chunks.append(current)
            current = block
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


async def _send(api: TelegramAPI, chat_id: int, text: str) -> None:
    for chunk in _chunks(text):
        await api.send_message(chat_id, chunk)


def _sender_name(sender: dict) -> tuple[str | None, str | None, str | None]:
    return (
        sender.get("username"),
        sender.get("first_name"),
        sender.get("last_name"),
    )


async def _ensure_account(telegram_id: int, sender: dict) -> User:
    username, first_name, last_name = _sender_name(sender)
    async with AsyncSessionLocal() as db:
        return await get_or_create_account(
            db,
            telegram_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
        )


async def _ratings_count(db: AsyncSession, user_id: int) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(UserRating)
        .where(UserRating.user_id == user_id)
    )
    return int(count or 0)


def _not_subscribed_text() -> str:
    return (
        "Персональный подбор доступен по активной подписке.\n\n"
        "Нажмите «Ввести код» и отправьте код вида "
        "<code>UJ-XXXX-XXXX-XXXX</code>. Код выдаёт администратор сервиса."
    )


def _subscribe_prompt() -> dict:
    return {
        "inline_keyboard": [
            [{"text": "🔑 Ввести код", "callback_data": "sub:enter"}]
        ]
    }


async def _handle_start(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    sender: dict,
) -> None:
    user = await _ensure_account(telegram_id, sender)
    async with AsyncSessionLocal() as db:
        ratings = await _ratings_count(db, user.id)

    hint = (
        f"Начните с кнопки «{MENU_RANDOM}» — я пришлю карточку фильма."
        if ratings == 0
        else f"Продолжайте оценивать — кнопка «{MENU_RECOMMEND}» станет точнее."
    )
    await api.send_message(
        chat_id,
        f"Привет, <b>{html.escape(user.display_name)}</b>! "
        "Это «УжеВидел» — личный подбор фильмов.\n\n"
        "У вас здесь отдельный аккаунт: оценки, вкус и подписка хранятся в "
        "боте и не связаны с сайтом.\n\n"
        f"Оценок: <b>{ratings}</b>. {hint}\n\n"
        "Управление — кнопками внизу. Можно поставить лайк/дизлайк или "
        "переключиться на оценку цифрами.",
        reply_markup=MAIN_MENU,
    )


async def _handle_status(api: TelegramAPI, chat_id: int, telegram_id: int) -> None:
    async with AsyncSessionLocal() as db:
        user = await get_or_create_account(db, telegram_id)
        ratings = await _ratings_count(db, user.id)
        name = user.display_name
        username = user.telegram_username

    account = html.escape(name)
    if username:
        account += f" (@{html.escape(username)})"
    await api.send_message(
        chat_id,
        "<b>Ваш аккаунт в боте</b>\n\n"
        f"Имя: {account}\n"
        f"Оценок: <b>{ratings}</b>\n"
        f"{_format_subscription(user)}",
        reply_markup=MAIN_MENU,
    )


async def _handle_random(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    sender: dict,
) -> None:
    RECO_QUEUES.pop(chat_id, None)
    await _send_next_movie(
        api, chat_id, telegram_id, sender, force_random=True
    )


async def _save_rating(
    db: AsyncSession,
    user: User,
    score: float,
    title: str,
) -> str:
    """
    Ищет фильм по названию и сохраняет оценку.

    Возвращает готовый текст ответа, чтобы команду можно было тестировать
    без Telegram. Коммит делает сама: это одна атомарная операция.
    """
    matches = await fuzzy_search_movies(db, title, limit=5)
    if not matches:
        return (
            f"Не нашёл фильм «{html.escape(title)}» в базе.\n\n"
            "Попробуйте другое название или проверьте раскладку."
        )

    movie = matches[0]
    verdict = "like" if score >= 6.5 else "dislike"
    count = await _upsert_rating(
        db,
        user,
        movie,
        status="watched",
        quick_verdict=verdict,
        score=score,
    )

    text = (
        "✅ <b>Оценка сохранена</b>\n\n"
        f"<b>{html.escape(_movie_title(movie))}</b> ({movie.release_year}) — "
        f"<b>{score:g}/10</b>\n"
        f"Всего оценок: {count}"
    )
    if count < 5:
        text += (
            "\n\nОцените ещё несколько фильмов — рекомендации станут точнее."
        )
    return text


async def _handle_rate(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    args: str,
) -> None:
    parsed = _parse_rate_args(args)
    if parsed is None:
        await _send(
            api,
            chat_id,
            "Формат: <code>/rate 8 Название фильма</code>\n\n"
            "Оценка — от 1 до 10, можно дробную: <code>/rate 8.5 Матрица</code>.",
        )
        return

    score, title = parsed
    async with AsyncSessionLocal() as db:
        user = await get_or_create_account(db, telegram_id)
        text = await _save_rating(db, user, score, title)
    await _send(api, chat_id, text)


async def _handle_recommend(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    vibe: str,
) -> None:
    async with AsyncSessionLocal() as db:
        user = await get_or_create_account(db, telegram_id)
        ratings = await _ratings_count(db, user.id)

    if not is_active(user.subscription_until):
        await api.send_message(
            chat_id,
            _not_subscribed_text(),
            reply_markup=_subscribe_prompt(),
        )
        return

    await _send(api, chat_id, "Подбираю фильмы…")

    # Импорт тяжёлый (torch/модели), поэтому не тянем его при старте бота:
    # /help и /status должны отвечать даже до загрузки ML.
    from ml.recommender import recommend_for_user

    async with AsyncSessionLocal() as db:
        items = await recommend_for_user(
            db,
            user.id,
            vibe_query=vibe,
            limit=RECOMMEND_LIMIT,
        )

    if not items:
        await _send(
            api,
            chat_id,
            "Пока не удалось подобрать фильмы. Попробуйте позже или оцените "
            f"ещё несколько лент кнопкой «{MENU_RANDOM}».",
        )
        return

    if ratings < 5:
        await _send(
            api,
            chat_id,
            "Оценок пока мало, поэтому подборка осторожная. "
            "Чем больше оценок, тем точнее.",
        )

    first = items[0]
    RECO_QUEUES[chat_id] = [
        (item.movie.id, list(item.reasons or [])) for item in items[1:]
    ]
    await _send_movie_card(
        api,
        chat_id,
        first.movie,
        reasons=list(first.reasons or []),
        mode="reco",
    )


async def _handle_subscribe(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    args: str,
) -> None:
    code = args.strip()
    if not code:
        await api.send_message(
            chat_id,
            "Отправьте код подписки одним сообщением: "
            "<code>UJ-XXXX-XXXX-XXXX</code>",
            reply_markup={
                "force_reply": True,
                "input_field_placeholder": "UJ-XXXX-XXXX-XXXX",
            },
        )
        return

    async with AsyncSessionLocal() as db:
        try:
            # Тот же DB-backed лимит, что и на сайте, но ключ — Telegram-аккаунт.
            await enforce_attempt_limits(
                db,
                [
                    AttemptLimit(
                        "subscription-telegram",
                        str(telegram_id),
                        settings.subscription_code_attempts,
                        settings.subscription_code_window_seconds,
                    )
                ],
            )
        except HTTPException as exc:
            await _send(api, chat_id, str(exc.detail))
            return

        user = await get_or_create_account(db, telegram_id)
        try:
            await activate_subscription(db, user, code)
            await db.commit()
        except CodeNotFound:
            await db.rollback()
            await _send(
                api,
                chat_id,
                "Код не найден. Проверьте раскладку и дефисы: "
                "<code>UJ-XXXX-XXXX-XXXX</code>.",
            )
            return
        except CodeAlreadyActivated:
            await db.rollback()
            await _send(
                api,
                chat_id,
                "Этот код уже был активирован. Каждый код одноразовый.",
            )
            return
        except Exception:
            await db.rollback()
            raise

        await db.refresh(user)
        until = user.subscription_until
        until_text = (
            until.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
            if until is not None
            else "—"
        )
        left = _format_remaining(remaining_seconds(until))

    await api.send_message(
        chat_id,
        "✅ <b>Подписка активирована</b>\n\n"
        f"Действует до <b>{until_text}</b> (осталось {left}).\n\n"
        f"Теперь доступна кнопка «{MENU_RECOMMEND}».",
        reply_markup=MAIN_MENU,
    )


def _looks_like_subscription_code(text: str) -> bool:
    value = (text or "").strip().upper()
    return value.startswith("UJ") and len(value) >= 8


async def _delete_card(
    api: TelegramAPI, chat_id: int, message_id: int | None
) -> None:
    if not isinstance(message_id, int):
        return
    try:
        await api.delete_message(chat_id, message_id)
    except (TelegramAPIError, httpx.HTTPError):
        # Старое сообщение могло быть уже удалено или доступно только на чтение.
        logger.debug("Не удалось удалить карточку %s", message_id)


async def _handle_menu_text(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    sender: dict,
    text: str,
) -> bool:
    """Обрабатывает кнопки главного меню. True — текст был командой меню."""
    value = (text or "").strip()
    if value in (MENU_RANDOM, "Оценивать", "Случайный фильм"):
        await _handle_random(api, chat_id, telegram_id, sender)
        return True
    if value in (MENU_RECOMMEND, "Рекомендации", "Подборка"):
        await _handle_recommend(api, chat_id, telegram_id, "")
        return True
    if value in (MENU_STATUS, "Статус"):
        await _handle_status(api, chat_id, telegram_id)
        return True
    if value in (MENU_SUBSCRIBE, "Подписка"):
        async with AsyncSessionLocal() as db:
            user = await get_or_create_account(db, telegram_id)
            subscription = _format_subscription(user)
        await api.send_message(
            chat_id,
            f"<b>Подписка</b>\n\n{subscription}",
            reply_markup=_subscribe_prompt(),
        )
        return True
    if value in (MENU_HELP, "Помощь", "Справка"):
        await api.send_message(
            chat_id, HELP_TEXT, reply_markup=MAIN_MENU
        )
        return True
    return False


async def _handle_callback(api: TelegramAPI, callback: dict) -> None:
    callback_id = callback.get("id")
    data = (callback.get("data") or "").strip()
    sender = callback.get("from") or {}
    telegram_id = sender.get("id")
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")

    if (
        not isinstance(callback_id, str)
        or not isinstance(chat_id, int)
        or not isinstance(telegram_id, int)
    ):
        return

    try:
        await _ensure_account(telegram_id, sender)
    except Exception:
        logger.exception("Не удалось создать аккаунт для %s", telegram_id)
        await api.answer_callback_query(
            callback_id, text="Не удалось открыть аккаунт", show_alert=True
        )
        return

    try:
        if data == "next":
            await api.answer_callback_query(callback_id)
            await _delete_card(api, chat_id, message_id)
            await _send_next_movie(api, chat_id, telegram_id, sender)
            return

        if data == "sub:enter":
            await api.answer_callback_query(callback_id)
            await api.send_message(
                chat_id,
                "Отправьте код подписки одним сообщением: "
                "<code>UJ-XXXX-XXXX-XXXX</code>",
                reply_markup={
                    "force_reply": True,
                    "input_field_placeholder": "UJ-XXXX-XXXX-XXXX",
                },
            )
            return

        parts = data.split(":")
        action = parts[0] if parts else ""

        if action == "n" and len(parts) >= 2:
            movie_id = int(parts[1])
            await api.edit_message_reply_markup(
                chat_id,
                message_id,
                reply_markup=_numeric_keyboard(movie_id),
            )
            await api.answer_callback_query(
                callback_id, text="Выберите оценку от 1 до 10"
            )
            return

        if action == "c" and len(parts) >= 2:
            movie_id = int(parts[1])
            await api.edit_message_reply_markup(
                chat_id,
                message_id,
                reply_markup=_card_keyboard(movie_id),
            )
            await api.answer_callback_query(callback_id, text="Оценки фильма")
            return

        if action in ("v", "sc", "s") and len(parts) >= 3:
            movie_id = int(parts[1])
            value = parts[2]

            async with AsyncSessionLocal() as db:
                user = await get_or_create_account(db, telegram_id)
                movie = await db.get(Movie, movie_id)
                if movie is None:
                    await api.answer_callback_query(
                        callback_id,
                        text="Фильм не найден в базе",
                        show_alert=True,
                    )
                    return

                if action == "v":
                    if value not in ("like", "dislike"):
                        return
                    answer = _rating_answer(movie, verdict=value)
                    count = await _upsert_rating(
                        db,
                        user,
                        movie,
                        status="watched",
                        quick_verdict=value,
                        score=None,
                    )
                elif action == "sc":
                    score = float(value)
                    if not 1.0 <= score <= 10.0:
                        return
                    verdict = "like" if score >= 6.5 else "dislike"
                    answer = _rating_answer(movie, score=score)
                    count = await _upsert_rating(
                        db,
                        user,
                        movie,
                        status="watched",
                        quick_verdict=verdict,
                        score=score,
                    )
                else:
                    if value not in ("watchlist", "not_watched"):
                        return
                    answer = _rating_answer(movie, status=value)
                    count = await _upsert_rating(
                        db,
                        user,
                        movie,
                        status=value,
                        quick_verdict=None,
                        score=None,
                    )

            if count < 5:
                answer += f"\nВсего оценок: {count}. Ещё пара — и подбор станет точнее."
            await api.answer_callback_query(callback_id, text=answer)
            await _delete_card(api, chat_id, message_id)
            await _send_next_movie(api, chat_id, telegram_id, sender)
            return

        await api.answer_callback_query(callback_id, text="Кнопка устарела")
    except Exception as exc:
        logger.error(
            "Ошибка callback %r: %s",
            data,
            _redact(str(exc)),
            exc_info=not isinstance(exc, httpx.HTTPError),
        )
        try:
            await api.answer_callback_query(
                callback_id,
                text="Не получилось. Попробуйте ещё раз.",
                show_alert=True,
            )
        except Exception:
            logger.exception("Не удалось ответить на callback")


async def _handle_update(api: TelegramAPI, update: dict) -> None:
    callback = update.get("callback_query")
    if isinstance(callback, dict):
        await _handle_callback(api, callback)
        return

    message = update.get("message")
    if not isinstance(message, dict):
        return

    chat_id = (message.get("chat") or {}).get("id")
    sender = message.get("from") or {}
    telegram_id = sender.get("id")
    if not isinstance(chat_id, int) or not isinstance(telegram_id, int):
        return

    # Любое сообщение создаёт аккаунт: отдельная регистрация не нужна.
    try:
        await _ensure_account(telegram_id, sender)
    except Exception:
        logger.exception("Не удалось создать аккаунт для %s", telegram_id)
        await _send(
            api,
            chat_id,
            "Не удалось создать аккаунт. Попробуйте ещё раз позже.",
        )
        return

    text = message.get("text") or ""
    command, args = _parse_command(text)

    try:
        if command == "start":
            await _handle_start(api, chat_id, telegram_id, sender)
        elif command == "help":
            await api.send_message(
                chat_id, HELP_TEXT, reply_markup=MAIN_MENU
            )
        elif command == "status":
            await _handle_status(api, chat_id, telegram_id)
        elif command == "random":
            await _handle_random(api, chat_id, telegram_id, sender)
        elif command == "rate":
            await _handle_rate(api, chat_id, telegram_id, args)
        elif command == "recommend":
            await _handle_recommend(api, chat_id, telegram_id, args)
        elif command == "subscribe":
            await _handle_subscribe(api, chat_id, telegram_id, args)
        elif command:
            await api.send_message(
                chat_id,
                "Неизвестная команда. /help — список доступных.",
                reply_markup=MAIN_MENU,
            )
        elif text and await _handle_menu_text(
            api, chat_id, telegram_id, sender, text
        ):
            return
        elif text and _looks_like_subscription_code(text):
            await _handle_subscribe(api, chat_id, telegram_id, text)
        else:
            await api.send_message(
                chat_id,
                "Выберите действие кнопками внизу: карточка фильма, "
                "рекомендации, статус или подписка. /help — подробнее.",
                reply_markup=MAIN_MENU,
            )
    except Exception as exc:
        # Пользователь не должен оставаться без ответа из-за сбоя модели/БД.
        # Для сетевых ошибок не печатаем traceback: в URL есть токен.
        logger.error(
            "Ошибка команды %r: %s",
            command,
            _redact(str(exc)),
            exc_info=not isinstance(exc, httpx.HTTPError),
        )
        try:
            await _send(
                api,
                chat_id,
                "Не удалось обработать команду. Попробуйте позже.",
            )
        except Exception:  # pragma: no cover - сеть/бот заблокирован
            logger.exception("Не удалось отправить сообщение об ошибке")


async def run_bot() -> int:
    if not settings.telegram_bot_token.strip():
        print(
            "TELEGRAM_BOT_TOKEN не задан — бот выключен.",
            file=sys.stderr,
        )
        return 1
    if not bot_configured():
        print(
            "TELEGRAM_BOT_TOKEN не задан — бот выключен.",
            file=sys.stderr,
        )
        return 1

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx/httpcore логируют полный URL, а в нём токен бота. Гасим их
    # INFO-логи, чтобы секрет не попадал в файлы и journald.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    install_dns_override()
    await init_db()

    api = TelegramAPI(
        settings.telegram_bot_token,
        settings.telegram_api_base,
        timeout=POLL_TIMEOUT + 15,
        connect_timeout=10,
        poll_timeout=POLL_TIMEOUT,
    )
    try:
        try:
            await api.delete_webhook()
            await api.set_my_commands(COMMANDS)
        except (httpx.HTTPError, TelegramAPIError) as exc:
            logger.warning("Не удалось подготовить бота: %s", _redact(str(exc)))

        logger.info(
            "Бот @%s запущен (long polling)",
            bot_username() or "без username",
        )
        offset = 0
        while True:
            try:
                updates = await api.get_updates(offset)
            except (httpx.HTTPError, TelegramAPIError) as exc:
                logger.warning("getUpdates: %s", _redact(str(exc)))
                await asyncio.sleep(3)
                continue

            for update in updates:
                update_id = int(update.get("update_id", 0))
                offset = max(offset, update_id + 1)
                try:
                    await _handle_update(api, update)
                except Exception:  # pragma: no cover - защита polling-цикла
                    logger.exception("Ошибка обработки update %s", update_id)
    finally:
        await api.close()


def main() -> int:
    try:
        return asyncio.run(run_bot())
    except KeyboardInterrupt:
        print("\nБот остановлен.", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
