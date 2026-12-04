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


async def _backfill_subscription_codes() -> None:
    """
    Переводит старые plaintext-коды на HMAC-хеши.

    Идемпотентно: после первого прогона в `code` уже лежит 64-символьный
    хеш, и выборка `LIKE 'UJ-%'` больше ничего не находит. В событиях
    истории plaintext заменяется маской, чтобы старые чеки не утекали.
    """
    from sqlalchemy import func, select

    from app.models import SubscriptionCode, SubscriptionEvent
    from app.subscriptions import CODE_HASH_LEN, hash_code, mask_code

    async with AsyncSessionLocal() as session:
        # Всё, что короче 64 символов, — старый plaintext-код.
        codes = (
            await session.execute(
                select(SubscriptionCode).where(
                    func.length(SubscriptionCode.code) != CODE_HASH_LEN
                )
            )
        ).scalars().all()
        for item in codes:
            plaintext = item.code
            item.code = hash_code(plaintext)
            item.code_masked = mask_code(plaintext)

        # В событиях уже замаскированные значения содержат `*`.
        events = (
            await session.execute(
                select(SubscriptionEvent).where(
                    SubscriptionEvent.code.is_not(None),
                    SubscriptionEvent.code.not_like("%*%"),
                    func.length(SubscriptionEvent.code) <= 32,
                )
            )
        ).scalars().all()
        for event in events:
            event.code = mask_code(event.code)

        if codes or events:
            await session.commit()
            logger.info(
                "Мигрировано кодов подписки: %s, событий истории: %s",
                len(codes),
                len(events),
            )


async def _backfill_referral_codes() -> None:
    """
    Выдаёт личный реферальный код старым аккаунтам.

    Идемпотентно: пользователи с кодом не выбираются. Коды генерируются
    заранее и проверяются на коллизии, чтобы уникальный индекс создавался
    уже по готовым данным.
    """
    from sqlalchemy import select

    from app.models import User
    from app.referrals import generate_referral_code

    async with AsyncSessionLocal() as session:
        users = (
            await session.execute(
                select(User).where(User.referral_code.is_(None))
            )
        ).scalars().all()
        if not users:
            return

        existing = set(
            (
                await session.execute(
                    select(User.referral_code).where(
                        User.referral_code.is_not(None)
                    )
                )
            ).scalars().all()
        )
        changed = 0
        for user in users:
            for _ in range(20):
                code = generate_referral_code()
                if code in existing:
                    continue
                user.referral_code = code
                existing.add(code)
                changed += 1
                break
        if changed:
            await session.commit()
            logger.info("Сгенерировано реферальных кодов: %s", changed)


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
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS telegram_username VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS telegram_notifications "
                "BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS referral_code VARCHAR(24)"
            )
        )
        # Коды хранятся как HMAC-SHA256 (64 hex-символа), поэтому старую
        # колонку VARCHAR(32) нужно расширить. Миграция идемпотентна.
        await conn.execute(
            text(
                "ALTER TABLE subscription_codes "
                "ALTER COLUMN code TYPE VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE subscription_codes "
                "ADD COLUMN IF NOT EXISTS code_masked VARCHAR(32)"
            )
        )

    await _backfill_subscription_codes()
    await _backfill_referral_codes()

    # Уникальный индекс создаём после backfill: на существующей таблице
    # create_all не добавляет индексы для новой колонки.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_referral_code "
                "ON users (referral_code)"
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
