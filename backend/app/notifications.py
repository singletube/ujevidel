"""
Telegram-уведомления «УжеВидел».

Сервис не зависит от HTTP-запроса: его вызывают API-роутеры после коммита и
фоновая задача polling-бота. Каждое сообщение проходит через:

1. проверку привязки и явного согласия пользователя;
2. уникальный `dedupe_key` в `notification_logs`;
3. отправку с коротким таймаутом;
4. удаление claim-записи при сетевой ошибке, чтобы попытка могла повториться.

Ошибки Telegram никогда не пробрасываются в основной сценарий: пользователь
должен получить ответ сайта, даже если бот временно недоступен.
"""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.database import AsyncSessionLocal
from app.models import NotificationLog, User
from app.subscriptions import utcnow
from app.telegram import bot_configured
from app.telegram_api import redact_telegram_error, send_telegram_message

logger = logging.getLogger("ujevidel.notifications")

PAIR_JOINED = "pair_joined"
PAIR_MATCH = "pair_match"
REFERRAL_BONUS = "referral_bonus"
SUBSCRIPTION_EXPIRY = "subscription_expiry"

MAX_TEXT_LEN = 4000
# Если процесс упал между claim и отправкой, запись можно переиспользовать.
STALE_CLAIM = timedelta(hours=1)


@dataclass(frozen=True)
class NotificationResult:
    # sent | skipped | duplicate | failed
    status: str
    error: str | None = None


def _format_until(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


async def notify_user(
    user_id: int,
    kind: str,
    text: str,
    dedupe_key: str,
) -> NotificationResult:
    """
    Отправляет одно сообщение, если пользователь привязан и согласен.

    `dedupe_key` должен быть стабильным для события: например,
    `pair_match:12:345:7`. Повторный вызов с тем же ключом вернёт `duplicate`.
    """
    if not bot_configured():
        return NotificationResult("skipped")
    if not dedupe_key:
        raise ValueError("dedupe_key обязателен")
    if len(text) > MAX_TEXT_LEN:
        text = text[: MAX_TEXT_LEN - 1] + "…"

    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if (
            user is None
            or user.telegram_id is None
            or not user.telegram_notifications
        ):
            return NotificationResult("skipped")

        # Просроченный claim от упавшего процесса не должен блокировать
        # повторную попытку навсегда.
        await db.execute(
            delete(NotificationLog).where(
                NotificationLog.dedupe_key == dedupe_key,
                NotificationLog.sent_at.is_(None),
                NotificationLog.created_at < utcnow() - STALE_CLAIM,
            )
        )

        claim = (
            await db.execute(
                pg_insert(NotificationLog)
                .values(
                    user_id=user.id,
                    kind=kind,
                    dedupe_key=dedupe_key,
                )
                .on_conflict_do_nothing(
                    index_elements=[NotificationLog.dedupe_key]
                )
                .returning(NotificationLog.id)
            )
        ).scalar_one_or_none()
        await db.commit()

        if claim is None:
            return NotificationResult("duplicate")

        try:
            await send_telegram_message(user.telegram_id, text)
        except Exception as exc:
            error = redact_telegram_error(str(exc))
            logger.warning(
                "Не удалось отправить уведомление %s пользователю %s: %s",
                kind,
                user_id,
                error,
            )
            # Освобождаем ключ: следующий запуск сможет повторить отправку.
            await db.execute(
                delete(NotificationLog).where(NotificationLog.id == claim)
            )
            await db.commit()
            return NotificationResult("failed", error)

        await db.execute(
            update(NotificationLog)
            .where(NotificationLog.id == claim)
            .values(sent_at=utcnow())
        )
        await db.commit()
        return NotificationResult("sent")


async def notify_pair_joined(
    pair_id: int,
    pair_name: str,
    new_member: User,
    existing_members: list[User],
) -> list[NotificationResult]:
    """Сообщает второму участнику, что партнёр присоединился к паре."""
    results: list[NotificationResult] = []
    for member in existing_members:
        if member.id == new_member.id:
            continue
        text = (
            f"💞 В паре «{html.escape(pair_name)}» новый участник: "
            f"<b>{html.escape(new_member.display_name)}</b>.\n\n"
            "Можно строить общую колоду и выбирать фильм вдвоём."
        )
        results.append(
            await notify_user(
                member.id,
                PAIR_JOINED,
                text,
                f"pair_joined:{pair_id}:{new_member.id}:{member.id}",
            )
        )
    return results


async def notify_pair_match(
    pair_id: int,
    movie_id: int,
    movie_title: str,
    members: list[User],
) -> list[NotificationResult]:
    """Сообщает обоим участникам пары, что фильм выбран единогласно."""
    results: list[NotificationResult] = []
    title = html.escape(movie_title)
    for member in members:
        partner_names = ", ".join(
            html.escape(other.display_name)
            for other in members
            if other.id != member.id
        )
        if partner_names:
            intro = f"Вы и <b>{partner_names}</b> оба выбрали"
        else:
            intro = "Вы выбрали"
        text = (
            f"🎬 <b>Мэтч в паре!</b>\n\n"
            f"{intro} «{title}».\n\n"
            "Приятного просмотра!"
        )
        results.append(
            await notify_user(
                member.id,
                PAIR_MATCH,
                text,
                f"pair_match:{pair_id}:{movie_id}:{member.id}",
            )
        )
    return results


async def notify_referral_bonus(
    referral_id: int | None,
    referrer_id: int,
    referred_id: int,
    referred_seconds: int,
    referrer_seconds: int,
) -> list[NotificationResult]:
    """
    Сообщает обоим участникам реферальной программы о начисленных днях.

    Имена читаются здесь, а не в роутере: функция может выполняться в
    background task после закрытия запросной сессии.
    """
    if referral_id is None:
        return []

    async with AsyncSessionLocal() as db:
        referrer = await db.get(User, referrer_id)
        referred = await db.get(User, referred_id)

    results: list[NotificationResult] = []
    referred_days = max(0, referred_seconds) // 86400
    referrer_days = max(0, referrer_seconds) // 86400

    if referred is not None and referred_days > 0:
        referrer_name = (
            html.escape(referrer.display_name)
            if referrer is not None
            else "пригласивший вас друг"
        )
        text = (
            "🎁 <b>Бонус за приглашение</b>\n\n"
            f"Вам начислено <b>{referred_days} дн.</b> подписки за то, "
            f"что вы пришли по ссылке {referrer_name}."
        )
        results.append(
            await notify_user(
                referred.id,
                REFERRAL_BONUS,
                text,
                f"referral_bonus:{referral_id}:{referred.id}",
            )
        )

    if referrer is not None and referrer_days > 0 and referred is not None:
        text = (
            "🎁 <b>Реферальный бонус</b>\n\n"
            f"<b>{html.escape(referred.display_name)}</b> активировал "
            "подписку по вашей ссылке. "
            f"Вам начислено <b>{referrer_days} дн.</b>"
        )
        results.append(
            await notify_user(
                referrer.id,
                REFERRAL_BONUS,
                text,
                f"referral_bonus:{referral_id}:{referrer.id}",
            )
        )

    return results


async def notify_subscription_expiry(
    user: User,
    until: datetime,
) -> NotificationResult:
    """Напоминает о скором окончании подписки один раз на каждый период."""
    text = (
        "⏳ <b>Подписка скоро закончится</b>\n\n"
        f"Она действует до <b>{_format_until(until)}</b>.\n\n"
        "Продлите её кодом в профиле на сайте, чтобы сохранить умный подбор "
        "и вайб-поиск."
    )
    return await notify_user(
        user.id,
        SUBSCRIPTION_EXPIRY,
        text,
        f"subscription_expiry:{user.id}:{int(until.timestamp())}",
    )
