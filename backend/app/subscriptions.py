"""
Тарифы подписки и утилиты для кодов активации.

Тарифы намеренно заданы в секундах: код хранит длительность, а не дату,
поэтому подписка продлевается от текущего момента (или от конца уже
оплаченного периода), а не «сгорает» с момента генерации кода.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

# Алфавит без визуально неоднозначных символов (0/O, 1/I/L),
# чтобы код можно было продиктовать по телефону.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_GROUPS = 3
CODE_GROUP_LEN = 4
CODE_PREFIX = "UJ"

HOUR = 60 * 60
DAY = 24 * HOUR

# key -> (человекочитаемое название, длительность).
# Месяц и год — календарные приближения, этого достаточно для подписки.
SUBSCRIPTION_PLANS: dict[str, dict[str, object]] = {
    "hour": {"label": "1 час", "seconds": HOUR},
    "day": {"label": "1 день", "seconds": DAY},
    "month": {"label": "1 месяц", "seconds": 30 * DAY},
    "quarter": {"label": "3 месяца", "seconds": 90 * DAY},
    "year": {"label": "1 год", "seconds": 365 * DAY},
}


def plan_seconds(plan: str) -> int:
    if plan not in SUBSCRIPTION_PLANS:
        raise ValueError(f"Неизвестный тариф подписки: {plan}")
    return int(SUBSCRIPTION_PLANS[plan]["seconds"])


def plan_label(plan: str) -> str:
    if plan not in SUBSCRIPTION_PLANS:
        return plan
    return str(SUBSCRIPTION_PLANS[plan]["label"])


def generate_code() -> str:
    """Генерирует код вида UJ-XXXX-XXXX-XXXX."""
    groups = [
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_LEN))
        for _ in range(CODE_GROUPS)
    ]
    return f"{CODE_PREFIX}-{'-'.join(groups)}"


def normalize_code(raw: str) -> str:
    """
    Приводит ввод пользователя к каноническому виду кода.

    Прощает отсутствие дефисов и пробелы: `uj abcd efgh jkmn` и
    `UJ-ABCD-EFGH-JKMN` дают один и тот же код.
    """
    text = "".join(ch for ch in raw.upper() if ch.isalnum())
    body_len = CODE_GROUPS * CODE_GROUP_LEN
    if text.startswith(CODE_PREFIX) and len(text) == len(CODE_PREFIX) + body_len:
        body = text[len(CODE_PREFIX):]
        groups = [
            body[i : i + CODE_GROUP_LEN]
            for i in range(0, body_len, CODE_GROUP_LEN)
        ]
        return f"{CODE_PREFIX}-{'-'.join(groups)}"
    return raw.strip().upper().replace(" ", "")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def subscription_end(
    current_until: datetime | None,
    seconds: int,
    now: datetime | None = None,
) -> datetime:
    """
    Куда сдвинется подписка после активации кода.

    Если подписка ещё активна — продлеваем от её конца, иначе от текущего
    момента. Так оплаченные дни не теряются при активации нового кода.
    """
    moment = now or utcnow()
    base = current_until if current_until and current_until > moment else moment
    return base + timedelta(seconds=seconds)


def remaining_seconds(subscription_until: datetime | None, now: datetime | None = None) -> int:
    if subscription_until is None:
        return 0
    moment = now or utcnow()
    left = (subscription_until - moment).total_seconds()
    return max(0, int(left))


def is_active(subscription_until: datetime | None, now: datetime | None = None) -> bool:
    return remaining_seconds(subscription_until, now=now) > 0
