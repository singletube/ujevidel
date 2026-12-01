import logging
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

logger = logging.getLogger(__name__)

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db() -> None:
    """Создает расширение pgvector и все таблицы при старте."""
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.run_sync(Base.metadata.create_all)
        # create_all не добавляет колонки в уже существующие таблицы.
        # Для подписок держим идемпотентную миграцию без Alembic.
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS subscription_until TIMESTAMPTZ"
            )
        )

    # ANN-индексы для быстрого поиска кандидатов по эмбеддингам.
    # Отдельные транзакции и best-effort: если pgvector не умеет HNSW,
    # приложение продолжит работать через точный перебор.
    index_ddls = (
        "CREATE INDEX IF NOT EXISTS ix_movies_item_embedding_hnsw "
        "ON movies USING hnsw (item_embedding vector_cosine_ops)",
        "CREATE INDEX IF NOT EXISTS ix_movies_vibe_embedding_hnsw "
        "ON movies USING hnsw (vibe_embedding vector_cosine_ops)",
    )
    for ddl in index_ddls:
        try:
            async with engine.begin() as conn:
                await conn.execute(text(ddl))
        except Exception as exc:  # pragma: no cover - зависит от версии pgvector
            logger.warning("Не удалось создать ANN-индекс: %s", exc)
