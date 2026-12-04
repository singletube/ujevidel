from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

CRITERIA_LABELS: dict[str, str] = {
    # Сюжет и смысл
    "script": "Сценарий / Сюжет",
    "plot_twist": "Твисты / Интрига",
    "dialogues": "Диалоги / Цитаты",
    "ending": "Сильная концовка",
    "depth": "Глубина / Философия",
    "originality": "Оригинальность идеи",
    # Визуал и звук
    "cinematography": "Операторская работа",
    "visual_style": "Визуальный стиль / Цветокор",
    "vfx": "Спецэффекты / Экшн",
    "costumes_decor": "Декорации и костюмы",
    "soundtrack": "Саундтрек / Музыка",
    "sound_design": "Звуковой дизайн",
    # Актеры и персонажи
    "acting": "Актерская игра",
    "characters": "Харизма / Развитие героев",
    "antagonist": "Крутой антагонист",
    "chemistry": "Химия персонажей",
    "directing": "Режиссура",
    # Атмосфера и эмоции
    "setting": "Сеттинг / Мир фильма",
    "atmosphere": "Атмосфера / Вайб",
    "pacing": "Темп / Динамика",
    "tension": "Саспенс / Напряжение",
    "humor": "Юмор / Ирония",
    "emotional": "Эмоции / Драматизм",
    "realism": "Реализм / Достоверность",
}

CriteriaKey = Literal[
    "script",
    "plot_twist",
    "dialogues",
    "ending",
    "depth",
    "originality",
    "cinematography",
    "visual_style",
    "vfx",
    "costumes_decor",
    "soundtrack",
    "sound_design",
    "acting",
    "characters",
    "antagonist",
    "chemistry",
    "directing",
    "setting",
    "atmosphere",
    "pacing",
    "tension",
    "humor",
    "emotional",
    "realism",
]


# --- Auth ---
class UserRegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=5, max_length=255)
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    # Необязательный реферальный код пригласившего: REF-XXXXXXXX.
    referral_code: str | None = Field(default=None, max_length=32)


class UserLoginRequest(BaseModel):
    username_or_email: str
    password: str


class UserPublic(BaseModel):
    id: int
    username: str
    email: str
    display_name: str
    avatar_color: str
    telegram_id: int | None = None
    telegram_username: str | None = None
    referral_code: str | None = None
    subscription_until: datetime | None = None
    subscription_active: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


# --- Subscriptions ---
class SubscriptionPlanOut(BaseModel):
    key: str
    label: str
    duration_seconds: int


class SubscriptionStatusOut(BaseModel):
    active: bool
    subscription_until: datetime | None = None
    remaining_seconds: int
    plans: list[SubscriptionPlanOut]


class SubscriptionActivateRequest(BaseModel):
    code: str = Field(min_length=4, max_length=64)


class SubscriptionActivateResponse(BaseModel):
    message: str
    activated_plan: str
    activated_plan_label: str
    subscription_until: datetime
    remaining_seconds: int
    active: bool
    # Бонус за первую активацию по реферальной программе (0, если не было).
    referral_bonus_seconds: int = 0
    referral_bonus_days: int = 0
    referral_message: str | None = None


class SubscriptionEventOut(BaseModel):
    id: int
    plan: str
    plan_label: str
    duration_seconds: int
    kind: str
    code: str | None = None
    batch: str | None = None
    previous_until: datetime | None = None
    new_until: datetime
    created_at: datetime


# --- Referrals ---
class ReferralApplyRequest(BaseModel):
    code: str = Field(min_length=3, max_length=32)


class ReferralItemOut(BaseModel):
    id: int
    display_name: str
    username: str
    status: str
    source: str
    bonus_days: int
    referrer_reward_seconds: int
    referred_reward_seconds: int
    capped: bool = False
    created_at: datetime
    rewarded_at: datetime | None = None


class ReferralAppliedOut(BaseModel):
    referrer_display_name: str
    referrer_username: str
    code: str
    status: str
    bonus_days: int
    created_at: datetime
    rewarded_at: datetime | None = None


class ReferralInfoOut(BaseModel):
    code: str
    link_path: str
    bonus_days: int
    bonus_seconds: int
    invited_count: int
    rewarded_count: int
    bonus_seconds_earned: int
    bonus_days_earned: int
    max_rewards: int
    rewards_left: int | None = None
    can_apply: bool
    applied: ReferralAppliedOut | None = None
    referrals: list[ReferralItemOut]


class ReferralApplyResponse(BaseModel):
    message: str
    applied: ReferralAppliedOut


# --- Import history ---
class HistoryImportRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2_000_000)
    dry_run: bool = False


class HistoryImportPreviewItemOut(BaseModel):
    line: int
    title: str
    year: int | None = None
    movie_id: int | None = None
    matched_title: str | None = None
    matched_year: int | None = None
    status: str
    score: float | None = None
    verdict: str | None = None
    action: Literal["create", "update", "skip"]
    match: str


class HistoryImportMissOut(BaseModel):
    line: int
    title: str
    year: int | None = None
    reason: str


class HistoryImportResultOut(BaseModel):
    dry_run: bool
    total: int
    imported: int
    updated: int
    skipped: int
    not_found_count: int
    not_found: list[HistoryImportMissOut]
    errors: list[str]
    preview: list[HistoryImportPreviewItemOut]


# --- Telegram ---
class TelegramStatusOut(BaseModel):
    configured: bool
    linked: bool
    telegram_id: int | None = None
    telegram_username: str | None = None
    # Явное согласие на уведомления. Не зависит от факта привязки.
    notifications_enabled: bool = False


class TelegramSettingsRequest(BaseModel):
    notifications_enabled: bool


class TelegramLinkOut(BaseModel):
    deep_link: str
    token: str
    expires_at: datetime
    bot_username: str


# --- Admin ---
class AdminLoginRequest(BaseModel):
    secret: str = Field(min_length=1, max_length=200)


class AdminLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AdminCodeOut(BaseModel):
    id: int
    # Полный код в БД не хранится — только маска для списка.
    code_masked: str
    plan: str
    plan_label: str
    duration_seconds: int
    batch: str | None = None
    is_used: bool
    activated_at: datetime | None = None
    activated_by_user_id: int | None = None
    activated_by_username: str | None = None
    created_at: datetime


class AdminBatchOut(BaseModel):
    batch: str | None = None
    total: int
    used: int
    free: int


class AdminGenerateCodesRequest(BaseModel):
    plan: str
    count: int = Field(default=1, ge=1, le=100)
    batch: str | None = Field(default=None, max_length=64)


class AdminGenerateCodesResponse(BaseModel):
    plan: str
    plan_label: str
    count: int
    codes: list[str]


class AdminUserOut(BaseModel):
    id: int
    username: str
    display_name: str
    email: str
    subscription_active: bool
    subscription_until: datetime | None = None
    created_at: datetime


class AdminUserHistoryOut(BaseModel):
    user: AdminUserOut
    events: list[SubscriptionEventOut]


# --- Movies & Ratings ---
class MovieOut(BaseModel):
    id: int
    imdb_id: str | None = None
    tmdb_id: int | None = None
    kp_id: int | None = None
    title_ru: str
    title_orig: str
    release_year: int
    runtime_minutes: int | None = None
    overview: str
    poster_url: str | None = None
    backdrop_url: str | None = None
    genres: list[str]
    countries: list[str]
    directors: list[str]
    cinematographers: list[str]
    cast_members: list[str]
    keywords: list[str]
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    kp_rating: float | None = None
    kp_votes: int | None = None
    criteria_profile: dict[str, float] = Field(default_factory=dict)

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _fill_dynamic_kp_poster(self) -> "MovieOut":
        # Картинки не храним в БД/локально — формируем ссылку на CDN Кинопоиска на лету по kp_id
        if not self.poster_url and self.kp_id:
            self.poster_url = f"https://st.kp.yandex.net/images/film_big/{self.kp_id}.jpg"
        return self


class UserRatingOut(BaseModel):
    id: int
    movie_id: int
    status: str
    quick_verdict: str | None = None
    score: float | None = None
    liked_criteria: list[str]
    disliked_criteria: list[str]
    updated_at: datetime

    model_config = {"from_attributes": True}


class CollectionItemOut(BaseModel):
    movie: MovieOut
    rating: UserRatingOut


class FavoriteActorOut(BaseModel):
    id: int
    name: str
    photo_url: str | None = None

    model_config = {"from_attributes": True}


class ActorSearchItem(BaseModel):
    name: str
    photo_url: str | None = None
    movies_count: int = 0
    is_favorite: bool = False


class RateMovieRequest(BaseModel):
    status: Literal["watched", "watchlist", "not_watched"] = "watched"
    quick_verdict: Literal["like", "dislike"] | None = None
    score: float | None = Field(default=None, ge=1.0, le=10.0)
    clear_score: bool = False
    liked_criteria: list[str] | None = None
    disliked_criteria: list[str] | None = None


class RateMovieResponse(BaseModel):
    rating: UserRatingOut
    # Если оценка заметно выше/ниже нормы и критерии еще не заполнены — подсказываем UI открыть шторку тегов
    ask_criteria_feedback: Literal["positive", "negative"] | None = None


# --- Онбординг-калибровка ---
class CalibrationRating(BaseModel):
    movie_id: int
    status: Literal["watched", "watchlist", "not_watched"] = "watched"
    quick_verdict: Literal["like", "dislike"] | None = None
    score: float | None = Field(default=None, ge=1.0, le=10.0)

    @model_validator(mode="after")
    def _require_signal(self) -> "CalibrationRating":
        # «Просмотрен», но без вердикта и без оценки — это не сигнал вкуса.
        if (
            self.status == "watched"
            and self.quick_verdict is None
            and self.score is None
        ):
            raise ValueError("Для просмотренного фильма нужен вердикт или оценка")
        return self


class CalibrationSubmitRequest(BaseModel):
    ratings: list[CalibrationRating] = Field(min_length=1, max_length=50)


class CalibrationSubmitResponse(BaseModel):
    saved: int
    skipped: int


class CalibrationStatusOut(BaseModel):
    rated_count: int
    min_ratings: int
    needs_calibration: bool


# --- Recommendations ---
class RecommendationItemOut(BaseModel):
    movie: MovieOut
    match_score: float
    vibe_similarity: float
    neural_score: float
    # Сколько любимых актеров пользователя играет в фильме (приоритет при равном совпадении)
    favorite_actor_hits: int = 0
    reasons: list[str]


class TasteStatItem(BaseModel):
    name: str
    weight: float
    count: int


class TasteProfileOut(BaseModel):
    total_watched: int
    total_watchlist: int
    avg_score: float | None = None
    top_criteria: list[TasteStatItem]
    top_directors: list[TasteStatItem]
    top_cinematographers: list[TasteStatItem]
    top_actors: list[TasteStatItem]
    top_genres: list[TasteStatItem]
    neural_model_ready: bool
    device: str


# --- Teams ---
class TeamCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    vibe_prompt: str = Field(default="", max_length=255)
    allow_rewatch: bool = False


class TeamGenerateRequest(BaseModel):
    vibe_prompt: str = Field(default="", max_length=255)
    allow_rewatch: bool = False
    limit: int = Field(default=10, ge=3, le=20)


class TeamVoteRequest(BaseModel):
    movie_id: int
    vote: Literal["like", "dislike"]


class TeamMemberOut(BaseModel):
    user_id: int
    username: str
    display_name: str
    avatar_color: str


class TeamCandidateOut(BaseModel):
    movie: MovieOut
    team_score: float
    min_user_score: float
    mean_user_score: float
    reasons: list[str]
    favorite_actor_hits: int = 0
    liked_by_user_ids: list[int] = Field(default_factory=list)
    disliked_by_user_ids: list[int] = Field(default_factory=list)


class TeamStateOut(BaseModel):
    id: int
    code: str
    name: str
    host_user_id: int
    vibe_prompt: str
    allow_rewatch: bool
    status: str
    matched_movie: MovieOut | None = None
    members: list[TeamMemberOut]
    candidates: list[TeamCandidateOut]


class TeamPreviewOut(BaseModel):
    """Публичная информация о комнате для экрана приглашения (без авторизации)."""

    code: str
    name: str
    host_display_name: str
    member_count: int
    status: str
    vibe_prompt: str


# --- Pairs ---
class PairCreateRequest(BaseModel):
    name: str = Field(default="Наша пара", min_length=2, max_length=120)
    vibe_prompt: str = Field(default="", max_length=255)
    allow_rewatch: bool = False


class PairGenerateRequest(BaseModel):
    vibe_prompt: str = Field(default="", max_length=255)
    allow_rewatch: bool = False
    limit: int = Field(default=10, ge=3, le=20)


class PairVoteRequest(BaseModel):
    movie_id: int
    vote: Literal["like", "dislike"]


class PairMemberOut(BaseModel):
    user_id: int
    username: str
    display_name: str
    avatar_color: str


class PairCandidateOut(BaseModel):
    movie: MovieOut
    team_score: float
    min_user_score: float
    mean_user_score: float
    reasons: list[str]
    favorite_actor_hits: int = 0
    liked_by_user_ids: list[int] = Field(default_factory=list)
    disliked_by_user_ids: list[int] = Field(default_factory=list)


class PairStateOut(BaseModel):
    id: int
    code: str
    name: str
    created_by_user_id: int
    vibe_prompt: str
    allow_rewatch: bool
    # waiting | active | matched
    status: str
    matched_movie: MovieOut | None = None
    members: list[PairMemberOut]
    candidates: list[PairCandidateOut]


class PairPreviewOut(BaseModel):
    """Публичная информация о паре для экрана приглашения (без авторизации)."""

    code: str
    name: str
    creator_display_name: str
    member_count: int
    status: str
    vibe_prompt: str


class GuestJoinRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)


class GuestJoinResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic
    team: TeamStateOut
