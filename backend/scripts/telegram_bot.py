"""
Telegram-бот «УжеВидел».

Запуск (отдельный процесс, рядом с API):

    cd backend
    python -m scripts.telegram_bot

Бот работает через Bot API по long polling (`getUpdates`), поэтому ему не
нужен публичный HTTPS и вебхуки. Он использует ту же БД и ML-модель, что и
API. Если `TELEGRAM_BOT_TOKEN` не задан, скрипт завершается с кодом 1.

Команды:
    /start <token> — привязка аккаунта по одноразовой ссылке из профиля;
    /recommend [вайб] — персональные рекомендации (нужна подписка);
    /random — случайный непросмотренный фильм (бесплатно);
    /status — подписка и привязка;
    /help — справка;
    /unlink — отвязать Telegram.
"""

from __future__ import annotations

import asyncio
import html
import logging
import socket
import sys
from datetime import timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select

from app.config import settings
from app.database import AsyncSessionLocal, init_db
from app.models import Movie, User, UserRating
from app.subscriptions import is_active, remaining_seconds
from app.telegram import (
    bot_configured,
    bot_username,
    consume_link_token,
    find_user_by_telegram_id,
    unlink_user,
)

logger = logging.getLogger("ujevidel.telegram")

POLL_TIMEOUT = 30
MAX_MESSAGE_LEN = 4000
RECOMMEND_LIMIT = 5


def _redact(text: str) -> str:
    """Убирает токен бота из сообщений об ошибках и логов."""
    token = settings.telegram_bot_token.strip()
    if token:
        return text.replace(token, "***")
    return text

COMMANDS = [
    {"command": "recommend", "description": "Подобрать фильмы по вкусу"},
    {"command": "random", "description": "Случайный фильм из базы"},
    {"command": "status", "description": "Подписка и привязка"},
    {"command": "help", "description": "Справка"},
    {"command": "unlink", "description": "Отвязать Telegram"},
]

HELP_TEXT = (
    "<b>Что умеет бот</b>\n\n"
    "/recommend [вайб] — персональные рекомендации. Можно добавить настроение: "
    "<code>/recommend мрачный осенний</code>. Нужна активная подписка.\n"
    "/random — случайный непросмотренный фильм, бесплатно.\n"
    "/status — подписка и привязка аккаунта.\n"
    "/unlink — отвязать Telegram.\n\n"
    "Привязка: откройте профиль на сайте и нажмите «Привязать Telegram»."
)


class TelegramAPIError(RuntimeError):
    pass


_original_getaddrinfo = socket.getaddrinfo
_dns_override_installed = False


def install_dns_override() -> None:
    """
    Подменяет DNS только для хоста Bot API в текущем процессе.

    В некоторых сетях `api.telegram.org` резолвится в заблокированный IP,
    хотя другие IP Telegram доступны. Настройка `TELEGRAM_API_IP` позволяет
    подключиться к рабочему IP, сохранив настоящее имя для TLS/SNI.
    """
    global _dns_override_installed
    if _dns_override_installed or not settings.telegram_api_ip.strip():
        return

    host = urlparse(settings.telegram_api_base).hostname or "api.telegram.org"
    target_ip = settings.telegram_api_ip.strip()

    def _getaddrinfo(
        name,
        port,
        family=0,
        type=0,
        proto=0,
        flags=0,
    ):
        if name in (host, host.encode("utf-8")):
            return _original_getaddrinfo(
                target_ip, port, family, type, proto, flags
            )
        return _original_getaddrinfo(name, port, family, type, proto, flags)

    socket.getaddrinfo = _getaddrinfo
    _dns_override_installed = True
    logger.info(
        "Bot API DNS override: %s -> %s",
        host,
        target_ip,
    )


class TelegramAPI:
    """Минимальный async-клиент Bot API без сторонних обёрток."""

    def __init__(self, token: str, base_url: str) -> None:
        self._base = f"{base_url.rstrip('/')}/bot{token}"
        proxy = settings.telegram_proxy.strip() or None
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(POLL_TIMEOUT + 15, connect=10),
            proxy=proxy,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def call(self, method: str, **params):
        response = await self._client.post(f"{self._base}/{method}", json=params)
        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramAPIError(
                f"{method}: некорректный ответ HTTP {response.status_code}"
            ) from exc
        if not data.get("ok"):
            raise TelegramAPIError(
                f"{method}: {data.get('description', 'неизвестная ошибка')}"
            )
        return data.get("result")

    async def get_updates(self, offset: int) -> list[dict]:
        result = await self.call(
            "getUpdates",
            offset=offset,
            timeout=POLL_TIMEOUT,
            allowed_updates=["message"],
        )
        return result or []

    async def send_message(self, chat_id: int, text: str) -> None:
        await self.call(
            "send_message",
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )

    async def delete_webhook(self) -> None:
        # Polling и webhook взаимоисключающи. Если webhook когда-то включали,
        # getUpdates будет молча возвращать пустоту.
        await self.call("deleteWebhook", drop_pending_updates=False)

    async def set_my_commands(self) -> None:
        await self.call("setMyCommands", commands=COMMANDS)


def _parse_command(text: str) -> tuple[str, str]:
    """`/recommend@bot мрачный` → (`recommend`, `мрачный`)."""
    text = (text or "").strip()
    if not text.startswith("/"):
        return "", ""
    head, _, rest = text.partition(" ")
    command = head[1:].split("@", 1)[0].strip().lower()
    return command, rest.strip()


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
        "Подписка не активна. Введите код активации в профиле на сайте — "
        "после этого /recommend заработает."
    )


def _format_movie(movie: Movie, index: int | None = None, reasons: list[str] | None = None) -> str:
    title = html.escape(movie.title_ru or movie.title_orig or "Без названия")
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


async def _load_user(telegram_id: int) -> User | None:
    async with AsyncSessionLocal() as db:
        return await find_user_by_telegram_id(db, telegram_id)


def _not_linked_text() -> str:
    return (
        "Telegram не привязан к аккаунту.\n\n"
        "Откройте профиль на сайте и нажмите «Привязать Telegram», затем "
        "перейдите по ссылке. Ссылка одноразовая и живёт "
        f"{settings.telegram_link_ttl_minutes} минут."
    )


async def _handle_start(api: TelegramAPI, chat_id: int, args: str, telegram_id: int, username: str | None) -> None:
    if not args:
        user = await _load_user(telegram_id)
        if user is None:
            await _send(
                api,
                chat_id,
                "Привет! Это бот «УжеВидел».\n\n"
                "Я подбираю фильмы по вашему вкусу и показываю статус подписки.\n\n"
                + _not_linked_text()
                + "\n\n/help — список команд.",
            )
            return
        await _send(
            api,
            chat_id,
            f"Привет, <b>{html.escape(user.display_name)}</b>!\n"
            f"Аккаунт: @{html.escape(user.username)}\n"
            f"{_format_subscription(user)}\n\n"
            "Попробуйте /recommend или /random.",
        )
        return

    async with AsyncSessionLocal() as db:
        result = await consume_link_token(db, args, telegram_id, username)

    if result.status == "linked" and result.user is not None:
        await _send(
            api,
            chat_id,
            "Готово! Telegram привязан к аккаунту "
            f"<b>@{html.escape(result.user.username)}</b>.\n"
            f"{_format_subscription(result.user)}\n\n"
            "Попробуйте /recommend.",
        )
    elif result.status == "already_linked" and result.user is not None:
        await _send(
            api,
            chat_id,
            f"Telegram уже привязан к аккаунту <b>@{html.escape(result.user.username)}</b>.",
        )
    elif result.status == "expired":
        await _send(
            api,
            chat_id,
            "Ссылка привязки истекла. Сгенерируйте новую в профиле на сайте.",
        )
    elif result.status == "used":
        await _send(
            api,
            chat_id,
            "Эта ссылка уже использована. Сгенерируйте новую в профиле на сайте.",
        )
    elif result.status == "conflict":
        await _send(
            api,
            chat_id,
            "Этот Telegram уже привязан к другому аккаунту. "
            "Сначала отвяжите его в профиле того аккаунта.",
        )
    else:
        await _send(
            api,
            chat_id,
            "Ссылка недействительна. Сгенерируйте новую в профиле на сайте.",
        )


async def _handle_status(api: TelegramAPI, chat_id: int, telegram_id: int) -> None:
    user = await _load_user(telegram_id)
    if user is None:
        await _send(api, chat_id, _not_linked_text())
        return

    async with AsyncSessionLocal() as db:
        ratings = await db.scalar(
            select(func.count())
            .select_from(UserRating)
            .where(UserRating.user_id == user.id)
        )

    await _send(
        api,
        chat_id,
        f"Аккаунт: <b>@{html.escape(user.username)}</b>\n"
        f"Оценок в профиле: {int(ratings or 0)}\n"
        f"{_format_subscription(user)}",
    )


async def _handle_recommend(api: TelegramAPI, chat_id: int, telegram_id: int, vibe: str) -> None:
    user = await _load_user(telegram_id)
    if user is None:
        await _send(api, chat_id, _not_linked_text())
        return

    if not is_active(user.subscription_until):
        await _send(
            api,
            chat_id,
            "Персональный подбор доступен по активной подписке.\n\n"
            "Введите код активации в профиле на сайте — и команда заработает.",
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
        ratings = await db.scalar(
            select(func.count())
            .select_from(UserRating)
            .where(UserRating.user_id == user.id)
        )

    if not items:
        await _send(
            api,
            chat_id,
            "Пока не удалось подобрать фильмы. Попробуйте позже или добавьте оценки на сайте.",
        )
        return

    title = "Ваша подборка"
    if vibe:
        title += f" по вайбу «{html.escape(vibe)}»"
    text = f"<b>{title}</b>\n\n" + _format_recommendations(items)
    if int(ratings or 0) < 5:
        text += (
            "\n\n<i>Чем больше оценок на сайте, тем точнее подбор. "
            "Сейчас их немного.</i>"
        )
    await _send(api, chat_id, text)


async def _handle_random(api: TelegramAPI, chat_id: int, telegram_id: int) -> None:
    user = await _load_user(telegram_id)
    if user is None:
        await _send(api, chat_id, _not_linked_text())
        return

    async with AsyncSessionLocal() as db:
        watched = select(UserRating.movie_id).where(
            UserRating.user_id == user.id,
            UserRating.status == "watched",
        )
        movie = (
            await db.execute(
                select(Movie)
                .where(Movie.id.notin_(watched))
                .order_by(func.random())
                .limit(1)
            )
        ).scalar_one_or_none()

    if movie is None:
        await _send(api, chat_id, "В базе не осталось непросмотренных фильмов.")
        return

    await _send(api, chat_id, "Случайный фильм на вечер:\n\n" + _format_movie(movie))


async def _handle_unlink(api: TelegramAPI, chat_id: int, telegram_id: int) -> None:
    user = await _load_user(telegram_id)
    if user is None:
        await _send(api, chat_id, "Telegram и так не привязан.")
        return

    async with AsyncSessionLocal() as db:
        # Перечитываем в этой сессии, чтобы не привязывать объект к чужой.
        fresh = await find_user_by_telegram_id(db, telegram_id)
        if fresh is None:
            await _send(api, chat_id, "Telegram и так не привязан.")
            return
        await unlink_user(db, fresh)

    await _send(
        api,
        chat_id,
        "Telegram отвязан. Чтобы снова пользоваться ботом, привяжите аккаунт в профиле на сайте.",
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

    text = message.get("text") or ""
    username = sender.get("username")
    command, args = _parse_command(text)

    try:
        if command == "start":
            await _handle_start(api, chat_id, args, telegram_id, username)
        elif command == "help":
            await _send(api, chat_id, HELP_TEXT)
        elif command == "status":
            await _handle_status(api, chat_id, telegram_id)
        elif command == "recommend":
            await _handle_recommend(api, chat_id, telegram_id, args)
        elif command == "random":
            await _handle_random(api, chat_id, telegram_id)
        elif command == "unlink":
            await _handle_unlink(api, chat_id, telegram_id)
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
                "Я понимаю команды. Нажмите /help или попробуйте /recommend.",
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
            "Задайте TELEGRAM_BOT_USERNAME (без @), чтобы строить deep-link.",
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

    api = TelegramAPI(settings.telegram_bot_token, settings.telegram_api_base)
    try:
        try:
            await api.delete_webhook()
            await api.set_my_commands()
        except (httpx.HTTPError, TelegramAPIError) as exc:
            logger.warning("Не удалось подготовить бота: %s", _redact(str(exc)))

        logger.info("Бот @%s запущен (long polling)", bot_username())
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
