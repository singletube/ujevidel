"""
Синхронизация канонического реестра персон из текущей базы фильмов.

Собирает имена режиссёров, операторов и актёров, схлопывает варианты написания
(«Роббинс, Тим» == «Тим Роббинс») и обновляет таблицу people.

Запуск из backend/:
    python -m scripts.sync_people
"""

import asyncio

from sqlalchemy import func, select

from app.database import AsyncSessionLocal, init_db
from app.models import Movie, Person
from app.people import sync_people_from_movies


async def run_sync() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        movies = list((await db.execute(select(Movie))).scalars().all())
        stats = await sync_people_from_movies(db, movies)
        await db.commit()
        total = await db.scalar(select(func.count()).select_from(Person))

    print(
        "Реестр персон обновлен: "
        f"увидено {stats['seen']}, создано {stats['created']}, "
        f"добавлено вариантов написания {stats['aliases_added']}, "
        f"всего в базе {total}."
    )


if __name__ == "__main__":
    asyncio.run(run_sync())
