"""
Предобучение Two-Tower на оценках MovieLens.

Запуск из папки backend/:
    python -m scripts.pretrain_movielens

Скрипт скачивает MovieLens (если его ещё нет), сопоставляет фильмы с нашей
базой по названию и году и сохраняет чекпоинт two_tower_pretrained.pt.
Обычное обучение (`python -m ml.train_two_tower`) затем дообучает модель
на реальных оценках, стартуя с этого чекпоинта.
"""

import argparse
import asyncio

from app.database import AsyncSessionLocal, init_db
from ml.train_two_tower import pretrain_on_movielens


async def _main(epochs: int, max_samples: int, max_history: int) -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        result = await pretrain_on_movielens(
            db,
            epochs=epochs,
            max_samples=max_samples,
            max_history=max_history,
        )
        print("Предобучение завершено:", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Предобучение на MovieLens")
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--max-samples", type=int, default=20000)
    parser.add_argument("--max-history", type=int, default=16)
    args = parser.parse_args()
    asyncio.run(_main(args.epochs, args.max_samples, args.max_history))
