from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CRITERIA_LABELS: dict[str, str] = {
    "setting": "Сеттинг / Атмосфера",
    "acting": "Актерская игра",
    "directing": "Режиссура",
    "cinematography": "Операторская работа",
    "script": "Сценарий / Твисты",
    "soundtrack": "Саундтрек",
    "pacing": "Темп / Динамика",
}

CriteriaKey = Literal[
    "setting",
    "acting",
    "directing",
    "cinematography",
    "script",
    "soundtrack",
    "pacing",
]


# --- Auth ---
class UserRegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=5, max_length=255)
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=6, max_length=128)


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
    created_at: datetime

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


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


class RateMovieRequest(BaseModel):
    status: Literal["watched", "watchlist", "not_watched"] = "watched"
    quick_verdict: Literal["like", "dislike"] | None = None
    score: float | None = Field(default=None, ge=1.0, le=10.0)
    liked_criteria: list[str] = Field(default_factory=list)
    disliked_criteria: list[str] = Field(default_factory=list)


class RateMovieResponse(BaseModel):
    rating: UserRatingOut
    # Если оценка заметно выше/ниже нормы и критерии еще не заполнены — подсказываем UI открыть шторку тегов
    ask_criteria_feedback: Literal["positive", "negative"] | None = None


# --- Recommendations ---
class RecommendationItemOut(BaseModel):
    movie: MovieOut
    match_score: float
    vibe_similarity: float
    neural_score: float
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
