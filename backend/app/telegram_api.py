"""
Общий клиент Telegram Bot API.

Модуль используют и polling-процесс бота, и API-сервер для уведомлений.
Он не знает про БД и команды: только HTTP, DNS-обход и редактирование
секретов в ошибках.
"""

from __future__ import annotations

import socket
from urllib.parse import urlparse

import httpx

from app.config import settings

# Bot API отвечает на getUpdates не мгновенно: long polling держит соединение.
DEFAULT_TIMEOUT = 45.0
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_POLL_TIMEOUT = 30

_original_getaddrinfo = socket.getaddrinfo
_dns_override_installed = False


class TelegramAPIError(RuntimeError):
    """Ошибка Telegram Bot API или некорректный ответ."""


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


def redact_telegram_error(text: str) -> str:
    """Убирает токен бота из сообщений об ошибках и логов."""
    token = settings.telegram_bot_token.strip()
    if token:
        return text.replace(token, "***")
    return text


class TelegramAPI:
    """Минимальный async-клиент Bot API без сторонних обёрток."""

    def __init__(
        self,
        token: str,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        poll_timeout: int = DEFAULT_POLL_TIMEOUT,
    ) -> None:
        self._base = f"{base_url.rstrip('/')}/bot{token}"
        self._poll_timeout = poll_timeout
        proxy = settings.telegram_proxy.strip() or None
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=connect_timeout),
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
            timeout=self._poll_timeout,
            allowed_updates=["message", "callback_query"],
        )
        return result or []

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict | None = None,
    ) -> None:
        params: dict = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        await self.call("sendMessage", **params)

    async def send_photo(
        self,
        chat_id: int,
        photo: str,
        *,
        caption: str | None = None,
        reply_markup: dict | None = None,
    ) -> None:
        params: dict = {"chat_id": chat_id, "photo": photo}
        if caption:
            params["caption"] = caption
            params["parse_mode"] = "HTML"
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        await self.call("sendPhoto", **params)

    async def edit_message_reply_markup(
        self,
        chat_id: int,
        message_id: int,
        *,
        reply_markup: dict | None = None,
    ) -> None:
        await self.call(
            "editMessageReplyMarkup",
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=reply_markup or {"inline_keyboard": []},
        )

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        await self.call(
            "deleteMessage", chat_id=chat_id, message_id=message_id
        )

    async def answer_callback_query(
        self,
        callback_query_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:
        params: dict = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
        }
        if text:
            params["text"] = text
        await self.call("answerCallbackQuery", **params)

    async def delete_webhook(self) -> None:
        # Polling и webhook взаимоисключающи. Если webhook когда-то включали,
        # getUpdates будет молча возвращать пустоту.
        await self.call("deleteWebhook", drop_pending_updates=False)

    async def set_my_commands(self, commands: list[dict]) -> None:
        await self.call("setMyCommands", commands=commands)


async def send_telegram_message(
    chat_id: int,
    text: str,
    *,
    timeout: float = 8.0,
    connect_timeout: float = 5.0,
) -> None:
    """
    Отправляет одно сообщение отдельным короткоживущим клиентом.

    Уведомления не должны задерживать запрос пользователя: таймауты здесь
    заметно меньше, чем у long polling.
    """
    install_dns_override()
    api = TelegramAPI(
        settings.telegram_bot_token,
        settings.telegram_api_base,
        timeout=timeout,
        connect_timeout=connect_timeout,
    )
    try:
        await api.send_message(chat_id, text)
    finally:
        await api.close()
