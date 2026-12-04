"""
Telegram-бот «УжеВидел».

Запуск (отдельный процесс, рядом с API):

    cd backend
    python -m scripts.telegram_bot

Бот работает через Bot API по long polling (`getUpdates`), поэтому ему не
нужен публичный HTTPS и вебхуки. Он использует ту же PostgreSQL и ML-модель,
что и API, но аккаунты у бота собственные: каждый чат — отдельный
пользователь со своими оценками, вкусом и подпиской. Привязки к сайту нет.

Команды:
    /start — краткое знакомство;
    /recommend [вайб] — персональные рекомендации (нужна подписка);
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
    {"command": "random", "description": "Случайный фильм"},
    {"command": "recommend", "description": "Подборка по вкусу (подписка)"},
    {"command": "rate", "description": "Оценить: /rate 8 Название"},
    {"command": "status", "description": "Оценки и подписка"},
    {"command": "subscribe", "description": "Активировать код подписки"},
    {"command": "help", "description": "Справка"},
]

HELP_TEXT = (
    "<b>Что умеет бот</b>\n\n"
    "/random — случайный фильм, который вы ещё не оценивали. Бесплатно.\n"
    "/rate 8 Название — поставить оценку от 1 до 10.\n"
    "/recommend [вайб] — персональная подборка. Можно добавить настроение: "
    "<code>/recommend мрачный осенний</code>. Нужна подписка.\n"
    "/status — сколько оценок и что с подпиской.\n"
    "/subscribe UJ-XXXX-XXXX-XXXX — активировать код подписки.\n"
    "/help — эта справка.\n\n"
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
        "Подписка не активна. /recommend работает по коду активации: "
        "<code>/subscribe UJ-XXXX-XXXX-XXXX</code>."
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


def _format_recommendations(items: list) -> str:
    blocks = [
        _format_movie(item.movie, index=index, reasons=item.reasons)
        for index, item in enumerate(items, start=1)
    ]
    return "\n\n".join(blocks)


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
        "Активируйте код: <code>/subscribe UJ-XXXX-XXXX-XXXX</code>. "
        "Код выдаёт администратор сервиса."
    )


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
        "Начните с /random — я покажу фильм, который вы ещё не оценивали."
        if ratings == 0
        else "Продолжайте оценивать — и /recommend станет точнее."
    )
    await _send(
        api,
        chat_id,
        f"Привет, <b>{html.escape(user.display_name)}</b>! "
        "Это «УжеВидел» — личный подбор фильмов.\n\n"
        "У вас здесь отдельный аккаунт: оценки, вкус и подписка хранятся в "
        "боте и не связаны с сайтом.\n\n"
        f"Оценок: <b>{ratings}</b>. {hint}\n\n"
        "/help — все команды.",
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
    await _send(
        api,
        chat_id,
        "<b>Ваш аккаунт в боте</b>\n\n"
        f"Имя: {account}\n"
        f"Оценок: <b>{ratings}</b>\n"
        f"{_format_subscription(user)}",
    )


async def _handle_random(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    sender: dict,
) -> None:
    user = await _ensure_account(telegram_id, sender)

    async with AsyncSessionLocal() as db:
        rated = select(UserRating.movie_id).where(UserRating.user_id == user.id)
        movie = (
            await db.execute(
                select(Movie)
                .where(Movie.id.notin_(rated))
                .order_by(func.random())
                .limit(1)
            )
        ).scalar_one_or_none()

    if movie is None:
        await _send(
            api,
            chat_id,
            "В базе не осталось фильмов, которые вы ещё не оценивали. "
            "Загляните в /recommend — там подборка по вкусу.",
        )
        return

    await _send(
        api,
        chat_id,
        "Случайный фильм на вечер:\n\n"
        + _format_movie(movie)
        + f"\n\nОценить: <code>/rate 8 {html.escape(_movie_title(movie))}</code>",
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
    rating = (
        await db.execute(
            select(UserRating).where(
                UserRating.user_id == user.id,
                UserRating.movie_id == movie.id,
            )
        )
    ).scalar_one_or_none()

    verdict = "like" if score >= 6.5 else "dislike"
    if rating is None:
        rating = UserRating(
            user_id=user.id,
            movie_id=movie.id,
            status="watched",
            quick_verdict=verdict,
            score=score,
            liked_criteria=[],
            disliked_criteria=[],
        )
        db.add(rating)
    else:
        rating.status = "watched"
        rating.quick_verdict = verdict
        rating.score = score

    await db.commit()
    count = await _ratings_count(db, user.id)

    text = (
        "✅ <b>Оценка сохранена</b>\n\n"
        f"<b>{html.escape(_movie_title(movie))}</b> ({movie.release_year}) — "
        f"<b>{score:g}/10</b>\n"
        f"Всего оценок: {count}"
    )
    if count < 5:
        text += (
            "\n\nОцените ещё несколько фильмов — /recommend станет точнее."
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
        await _send(api, chat_id, _not_subscribed_text())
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
            "ещё несколько лент командой /rate.",
        )
        return

    title = "Ваша подборка"
    if vibe:
        title += f" по вайбу «{html.escape(vibe)}»"
    text = f"<b>{title}</b>\n\n" + _format_recommendations(items)
    text += (
        "\n\n<i>Оценить: /rate 8 Название фильма. "
        "Чем больше оценок, тем точнее подбор.</i>"
    )
    if ratings < 5:
        text += (
            "\n\n<i>Сейчас оценок мало, поэтому подборка осторожная.</i>"
        )
    await _send(api, chat_id, text)


async def _handle_subscribe(
    api: TelegramAPI,
    chat_id: int,
    telegram_id: int,
    args: str,
) -> None:
    code = args.strip()
    if not code:
        await _send(
            api,
            chat_id,
            "Введите код активации: <code>/subscribe UJ-XXXX-XXXX-XXXX</code>",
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

    await _send(
        api,
        chat_id,
        "✅ <b>Подписка активирована</b>\n\n"
        f"Действует до <b>{until_text}</b> (осталось {left}).\n\n"
        "Теперь доступна команда /recommend.",
    )


async def _handle_update(api: TelegramAPI, update: dict) -> None:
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
            await _send(api, chat_id, HELP_TEXT)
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
            await _send(
                api,
                chat_id,
                "Неизвестная команда. /help — список доступных.",
            )
        else:
            await _send(
                api,
                chat_id,
                "Я понимаю команды. Попробуйте /random или "
                "<code>/rate 8 Название</code>. /help — всё остальное.",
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
