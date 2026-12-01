"""
Управление кодами активации подписки.

Запуск из папки backend/:

    # Сгенерировать 10 кодов на месяц и сохранить в файл
    python -m scripts.subscription_codes generate --plan month --count 10 --batch order-123 --out codes.txt

    # Показать непогашенные коды
    python -m scripts.subscription_codes list --unused

    # Отозвать (удалить) неиспользованный код
    python -m scripts.subscription_codes revoke --code UJ-XXXX-XXXX-XXXX

Тарифы: hour, day, month, quarter, year.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select

from app.database import AsyncSessionLocal, init_db
from app.models import SubscriptionCode
from app.subscriptions import (
    SUBSCRIPTION_PLANS,
    generate_code,
    normalize_code,
    plan_label,
    plan_seconds,
)


async def _unique_code(db) -> str:
    """Генерирует код, которого ещё нет в базе."""
    for _ in range(10):
        code = generate_code()
        existing = await db.execute(
            select(SubscriptionCode.id).where(SubscriptionCode.code == code)
        )
        if existing.scalar_one_or_none() is None:
            return code
    raise RuntimeError("Не удалось сгенерировать уникальный код")


async def generate_codes(
    plan: str,
    count: int,
    batch: str | None = None,
) -> list[str]:
    """Создаёт `count` кодов тарифа `plan` и возвращает их список."""
    if plan not in SUBSCRIPTION_PLANS:
        raise ValueError(f"Неизвестный тариф: {plan}")
    if count < 1:
        raise ValueError("Количество кодов должно быть положительным")

    await init_db()
    seconds = plan_seconds(plan)
    codes: list[str] = []
    async with AsyncSessionLocal() as db:
        for _ in range(count):
            code = await _unique_code(db)
            db.add(
                SubscriptionCode(
                    code=code,
                    plan=plan,
                    duration_seconds=seconds,
                    batch=batch,
                )
            )
            codes.append(code)
        await db.commit()
    return codes


async def list_codes(
    unused_only: bool = False,
    batch: str | None = None,
    limit: int = 200,
) -> list[SubscriptionCode]:
    await init_db()
    async with AsyncSessionLocal() as db:
        query = select(SubscriptionCode).order_by(SubscriptionCode.created_at.desc())
        if unused_only:
            query = query.where(SubscriptionCode.activated_at.is_(None))
        if batch:
            query = query.where(SubscriptionCode.batch == batch)
        query = query.limit(limit)
        result = await db.execute(query)
        return list(result.scalars().all())


async def revoke_code(raw_code: str) -> bool:
    """Удаляет неиспользованный код. Возвращает False, если код уже погашен."""
    code = normalize_code(raw_code)
    await init_db()
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(SubscriptionCode)
            .where(SubscriptionCode.code == code)
            .with_for_update()
        )
        subscription_code = result.scalar_one_or_none()
        if subscription_code is None:
            return False
        if subscription_code.activated_at is not None:
            raise ValueError("Код уже активирован, отзывать историю нельзя")
        await db.delete(subscription_code)
        await db.commit()
        return True


def _cmd_generate(args: argparse.Namespace) -> None:
    codes = asyncio.run(generate_codes(args.plan, args.count, args.batch))
    if args.out:
        path = Path(args.out)
        path.write_text("\n".join(codes) + "\n", encoding="utf-8")
        print(f"Записано {len(codes)} кодов в {path} ({plan_label(args.plan)})")
    else:
        print(f"Сгенерировано {len(codes)} кодов ({plan_label(args.plan)}):")
        print("\n".join(codes))


def _cmd_list(args: argparse.Namespace) -> None:
    codes = asyncio.run(list_codes(args.unused, args.batch, args.limit))
    if not codes:
        print("Кодов не найдено")
        return
    print(f"{'КОД':<20} {'ТАРИФ':<10} {'СТАТУС':<12} BATCH")
    for item in codes:
        status = "использован" if item.is_used else "свободен"
        print(f"{item.code:<20} {item.plan:<10} {status:<12} {item.batch or '-'}")


def _cmd_revoke(args: argparse.Namespace) -> None:
    try:
        removed = asyncio.run(revoke_code(args.code))
    except ValueError as exc:
        print(str(exc))
        raise SystemExit(1) from exc
    if removed:
        print(f"Код {normalize_code(args.code)} удалён")
    else:
        print("Код не найден")
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Коды активации подписки УжеВидел")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Сгенерировать коды")
    gen.add_argument("--plan", required=True, choices=list(SUBSCRIPTION_PLANS))
    gen.add_argument("--count", type=int, default=1)
    gen.add_argument("--batch", default=None)
    gen.add_argument("--out", default=None, help="Файл, куда записать коды")
    gen.set_defaults(func=_cmd_generate)

    lst = sub.add_parser("list", help="Показать коды")
    lst.add_argument("--unused", action="store_true")
    lst.add_argument("--batch", default=None)
    lst.add_argument("--limit", type=int, default=200)
    lst.set_defaults(func=_cmd_list)

    rev = sub.add_parser("revoke", help="Удалить неиспользованный код")
    rev.add_argument("--code", required=True)
    rev.set_defaults(func=_cmd_revoke)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
