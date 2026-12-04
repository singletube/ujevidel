from datetime import datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    avatar_color: Mapped[str] = mapped_column(String(20), default="#6366f1", nullable=False)
    # Связка с Telegram-ботом. telegram_id — числовой id чата, username —
    # человекочитаемый @ник для профиля (может отсутствовать).
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    telegram_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Пользователь явно включает уведомления в профиле. По умолчанию выключены:
    # привязка Telegram ещё не означает согласие на сообщения.
    telegram_notifications: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # Личный реферальный код. Не секрет: им делятся в ссылке ?ref=CODE.
    referral_code: Mapped[str | None] = mapped_column(
        String(24), unique=True, index=True, nullable=True
    )
    # Конец оплаченного периода подписки. NULL или прошлое — подписка неактивна.
    subscription_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    ratings: Mapped[list["UserRating"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    favorite_actors: Mapped[list["FavoriteActor"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def subscription_active(self) -> bool:
        return self.subscription_until is not None and self.subscription_until > utcnow()


class Movie(Base):
    __tablename__ = "movies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    imdb_id: Mapped[str | None] = mapped_column(String(20), unique=True, index=True, nullable=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, unique=True, index=True, nullable=True)
    kp_id: Mapped[int | None] = mapped_column(Integer, unique=True, index=True, nullable=True)

    title_ru: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    title_orig: Mapped[str] = mapped_column(String(255), nullable=False)
    release_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    runtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str] = mapped_column(Text, default="", nullable=False)
    poster_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    backdrop_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    genres: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    countries: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    directors: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    cinematographers: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    cast_members: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)

    imdb_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    imdb_votes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kp_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    kp_votes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Вектор атмосферы/вайба (384d) для семантического поиска в pgvector
    vibe_embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)
    # Вектор фильма от нашей PyTorch Two-Tower нейросети (64d)
    item_embedding: Mapped[list[float] | None] = mapped_column(Vector(64), nullable=True)
    # Оценочный профиль критериев фильма (setting, acting, directing, cinematography, script, soundtrack, pacing)
    criteria_profile: Mapped[dict[str, float]] = mapped_column(JSONB, default=dict, nullable=False)

    ratings: Mapped[list["UserRating"]] = relationship(back_populates="movie", cascade="all, delete-orphan")


class UserRating(Base):
    __tablename__ = "user_ratings"
    __table_args__ = (UniqueConstraint("user_id", "movie_id", name="uq_user_movie_rating"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    movie_id: Mapped[int] = mapped_column(ForeignKey("movies.id", ondelete="CASCADE"), index=True, nullable=False)

    # watched | watchlist | not_watched
    status: Mapped[str] = mapped_column(String(24), default="watched", nullable=False)
    # like | dislike | null
    quick_verdict: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Числовая оценка 1.0 - 10.0
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Теги критериев, которые особенно понравились / не понравились
    liked_criteria: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    disliked_criteria: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="ratings")
    movie: Mapped["Movie"] = relationship(back_populates="ratings")


class FavoriteActor(Base):
    """Любимый актер пользователя. Фильмы с ним получают приоритет в подборе."""

    __tablename__ = "favorite_actors"
    __table_args__ = (UniqueConstraint("user_id", "name_key", name="uq_user_favorite_actor"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    # Отображаемое имя (как в базе фильмов)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Нормализованное имя для сравнения (нижний регистр, ё->е, без пунктуации)
    name_key: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    photo_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="favorite_actors")


class PersonPhoto(Base):
    """Кэш фотографий персон (актеров), чтобы не дергать внешние API на каждый запрос."""

    __tablename__ = "person_photos"

    name_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    photo_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Person(Base):
    """
    Канонический реестр персон.

    key — стабильный ключ из нормализованного имени (без порядка слов и
    пунктуации). Внешние ID пока заполняются только для режиссёров IMDb;
    колонки TMDB/KP готовы к заполнению, когда появятся API-ключи.
    """

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Варианты написания, встреченные в базе фильмов
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)

    imdb_nconst: Mapped[str | None] = mapped_column(String(20), unique=True, index=True, nullable=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, unique=True, index=True, nullable=True)
    kp_id: Mapped[int | None] = mapped_column(Integer, unique=True, index=True, nullable=True)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(12), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    host_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    vibe_prompt: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    allow_rewatch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # lobby | voting | matched
    status: Mapped[str] = mapped_column(String(24), default="lobby", nullable=False)
    matched_movie_id: Mapped[int | None] = mapped_column(ForeignKey("movies.id", ondelete="SET NULL"), nullable=True)
    candidate_movie_ids: Mapped[list[int]] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    members: Mapped[list["TeamMember"]] = relationship(back_populates="team", cascade="all, delete-orphan")
    votes: Mapped[list["TeamVote"]] = relationship(back_populates="team", cascade="all, delete-orphan")


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id", name="uq_team_member"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    team: Mapped["Team"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship()


class TeamVote(Base):
    __tablename__ = "team_votes"
    __table_args__ = (UniqueConstraint("team_id", "user_id", "movie_id", name="uq_team_vote"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    movie_id: Mapped[int] = mapped_column(ForeignKey("movies.id", ondelete="CASCADE"), index=True, nullable=False)
    # like | dislike
    vote: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    team: Mapped["Team"] = relationship(back_populates="votes")


class Pair(Base):
    """
    Постоянный режим «Пара» на двух человек.

    В отличие от комнаты `Team`, пара не создаётся заново на каждый вечер:
    у неё один код-приглашение, двое участников и общая колода кандидатов.
    Подбор идёт тем же алгоритмом Least Misery, что и для тимы, но ровно
    для двух вкусов — без размывания на большую компанию.
    """

    __tablename__ = "pairs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(12), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vibe_prompt: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    allow_rewatch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # waiting — ждём второго участника; active — пара собрана; matched — общий фильм.
    status: Mapped[str] = mapped_column(String(24), default="waiting", nullable=False)
    matched_movie_id: Mapped[int | None] = mapped_column(
        ForeignKey("movies.id", ondelete="SET NULL"), nullable=True
    )
    candidate_movie_ids: Mapped[list[int]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    members: Mapped[list["PairMember"]] = relationship(
        back_populates="pair", cascade="all, delete-orphan"
    )
    votes: Mapped[list["PairVote"]] = relationship(
        back_populates="pair", cascade="all, delete-orphan"
    )


class PairMember(Base):
    __tablename__ = "pair_members"
    __table_args__ = (
        UniqueConstraint("pair_id", "user_id", name="uq_pair_member"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pair_id: Mapped[int] = mapped_column(
        ForeignKey("pairs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # У пользователя может быть только одна активная пара: уникальный индекс
    # не даёт случайно оказаться сразу в двух.
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    pair: Mapped["Pair"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship()


class PairVote(Base):
    __tablename__ = "pair_votes"
    __table_args__ = (
        UniqueConstraint("pair_id", "user_id", "movie_id", name="uq_pair_vote"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pair_id: Mapped[int] = mapped_column(
        ForeignKey("pairs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    movie_id: Mapped[int] = mapped_column(
        ForeignKey("movies.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # like | dislike
    vote: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    pair: Mapped["Pair"] = relationship(back_populates="votes")


class SubscriptionCode(Base):
    """
    Код активации подписки.

    Коды генерируются заранее (скрипт `scripts/subscription_codes.py`) и
    продаются/раздаются как обычные промокоды. Активация одноразовая:
    `activated_at` и `activated_by_user_id` фиксируют, кто и когда погасил код.

    В `code` хранится только HMAC-SHA256 от нормализованного кода. Plaintext
    существует лишь в момент генерации и в ответе админ-API/CLI. Для
    поддержки и списков хранится `code_masked` вида `UJ-****-****-JKMN`.
    """

    __tablename__ = "subscription_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    code_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # hour | day | month | quarter | year
    plan: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    # Метка партии/заказа, чтобы понимать, откуда код.
    batch: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    @property
    def is_used(self) -> bool:
        return self.activated_at is not None


class SubscriptionEvent(Base):
    """
    История продлений подписки.

    Событие пишется в той же транзакции, что и активация кода, поэтому
    история всегда совпадает с фактическим состоянием подписки. Поля
    кода/тарифа дублируются снимком: даже если код или тариф изменятся,
    чек останется корректным.
    """

    __tablename__ = "subscription_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Код мог быть удалён — снимок кода и партии остаётся в событии.
    code_id: Mapped[int | None] = mapped_column(
        ForeignKey("subscription_codes.id", ondelete="SET NULL"), nullable=True
    )
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    batch: Mapped[str | None] = mapped_column(String(64), nullable=True)
    plan: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    # activation — подписка была неактивна; extension — продление активной.
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    new_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Referral(Base):
    """
    Связка «пригласивший → приглашённый».

    Одна запись на приглашённого пользователя: привязка происходит при
    регистрации по ссылке или вручную до первой платной активации. Бонус
    начисляется один раз — в момент первой активации кода приглашённым.

    `status`:
    - `pending` — ждём первую платную активацию;
    - `rewarded` — бонус начислен (возможно, приглашающему 0 из-за лимита);
    - `rejected` — привязка отклонена (например, самореферал).
    """

    __tablename__ = "referrals"
    __table_args__ = (
        UniqueConstraint("referred_user_id", name="uq_referral_referred_user"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    referrer_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    referred_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Снимок кода приглашающего на момент привязки.
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    # registration | apply
    source: Mapped[str] = mapped_column(String(16), default="registration", nullable=False)
    # pending | rewarded | rejected
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    referrer_reward_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    referred_reward_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rewarded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class SubscriptionAttempt(Base):
    """
    Попытка ввода кода/секрета для DB-backed rate limit.

    Хранится в PostgreSQL, а не в памяти: лимит общий для всех воркеров,
    переживает перезапуск и не обнуляется при деплое. Строки старше окна
    удаляются при каждой новой попытке.
    """

    __tablename__ = "subscription_attempts"
    __table_args__ = (
        Index(
            "ix_subscription_attempts_lookup",
            "scope",
            "key",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # subscription-user | subscription-ip | admin-login-ip
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class TelegramLinkToken(Base):
    """
    Одноразовый токен привязки Telegram к аккаунту.

    Сайт генерирует токен и отдаёт deep-link `t.me/<bot>?start=<token>`.
    Бот обменивает токен на `users.telegram_id`. В БД хранится только
    SHA-256 от токена: утечка дампа не даёт привязать чужой Telegram.
    """

    __tablename__ = "telegram_link_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class NotificationLog(Base):
    """
    Журнал отправленных Telegram-уведомлений.

    `dedupe_key` уникален: повторный мэтч, повторная активация или рестарт
    фоновой задачи не приведут к дублю сообщения. Запись создаётся до отправки
    и удаляется при ошибке сети, поэтому неудачная попытка может повториться.
    """

    __tablename__ = "notification_logs"
    __table_args__ = (
        Index("ix_notification_logs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # pair_joined | pair_match | referral_bonus | subscription_expiry
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(
        String(200), unique=True, index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
