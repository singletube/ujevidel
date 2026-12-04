import secrets
import string
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import (
    create_access_token,
    decode_access_token,
    get_current_user,
    hash_password,
)
from app.database import AsyncSessionLocal, get_db
from app.models import Movie, Team, TeamMember, TeamVote, User
from app.referrals import ensure_referral_code
from app.schemas import (
    GuestJoinRequest,
    GuestJoinResponse,
    MovieOut,
    TeamCandidateOut,
    TeamCreateRequest,
    TeamGenerateRequest,
    TeamMemberOut,
    TeamPreviewOut,
    TeamStateOut,
    TeamVoteRequest,
    UserPublic,
)
from ml.recommender import recommend_for_team

router = APIRouter(tags=["teams"])


class TeamConnectionManager:
    """Менеджер WebSocket-подключений по коду комнаты."""

    def __init__(self) -> None:
        self.rooms: dict[str, list[WebSocket]] = defaultdict(list)

    async def connect(self, code: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.rooms[code].append(websocket)

    def disconnect(self, code: str, websocket: WebSocket) -> None:
        if code in self.rooms and websocket in self.rooms[code]:
            self.rooms[code].remove(websocket)

    async def broadcast(self, code: str, event: dict) -> None:
        dead: list[WebSocket] = []
        for ws in self.rooms.get(code, []):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(code, ws)


ws_manager = TeamConnectionManager()


def _generate_team_code(length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


# Комната на большую компанию теряет смысл: Least Misery начинает штрафовать
# любой фильм, а гостевые аккаунты проще спамить. Держим верхнюю границу.
MAX_TEAM_MEMBERS = 12

GUEST_AVATAR_PALETTE = (
    "#6366f1",
    "#ec4899",
    "#10b981",
    "#f59e0b",
    "#06b6d4",
    "#8b5cf6",
    "#ef4444",
)


async def _create_guest_user(db: AsyncSession, display_name: str) -> User:
    """
    Создаёт временного пользователя для входа в комнату по ссылке.

    Это полноценная запись User (нужна для TeamMember, голосов и токена),
    но с случайными username/email и неизвестным паролем. Позже такого
    гостя можно «привязать» к настоящему аккаунту отдельным флоу.
    """
    name = display_name.strip()[:60] or "Гость"

    for _ in range(5):
        suffix = secrets.token_hex(4)
        username = f"guest_{suffix}"
        existing = await db.execute(select(User).where(User.username == username))
        if existing.scalar_one_or_none() is not None:
            continue

        guest = User(
            username=username,
            email=f"{username}@guest.local",
            display_name=name,
            password_hash=hash_password(secrets.token_urlsafe(16)),
            avatar_color=secrets.choice(GUEST_AVATAR_PALETTE),
        )
        db.add(guest)
        await db.flush()
        await ensure_referral_code(db, guest)
        return guest

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Не удалось создать гостевой аккаунт",
    )


async def _load_team_by_code(db: AsyncSession, code: str) -> Team:
    res = await db.execute(
        select(Team)
        .options(selectinload(Team.members).selectinload(TeamMember.user))
        .options(selectinload(Team.votes))
        .where(Team.code == code.upper())
        .execution_options(populate_existing=True)
    )
    team = res.scalar_one_or_none()
    if team is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Комната не найдена")
    return team


async def _build_team_state(db: AsyncSession, team: Team) -> TeamStateOut:
    members_out = [
        TeamMemberOut(
            user_id=m.user.id,
            username=m.user.username,
            display_name=m.user.display_name,
            avatar_color=m.user.avatar_color,
        )
        for m in team.members
    ]

    matched_movie = None
    if team.matched_movie_id:
        m_res = await db.execute(select(Movie).where(Movie.id == team.matched_movie_id))
        m_obj = m_res.scalar_one_or_none()
        if m_obj:
            matched_movie = MovieOut.model_validate(m_obj)

    candidates_out: list[TeamCandidateOut] = []
    if team.candidate_movie_ids:
        # Загружаем кандидатов, сохраняя порядок
        m_res = await db.execute(select(Movie).where(Movie.id.in_(team.candidate_movie_ids)))
        movies_map = {m.id: m for m in m_res.scalars().all()}

        # Голоса по фильмам
        likes_by_movie: dict[int, list[int]] = defaultdict(list)
        dislikes_by_movie: dict[int, list[int]] = defaultdict(list)
        for v in team.votes:
            if v.vote == "like":
                likes_by_movie[v.movie_id].append(v.user_id)
            else:
                dislikes_by_movie[v.movie_id].append(v.user_id)

        # Пересчитываем/берем скоры для отображения
        scored = await recommend_for_team(
            db=db,
            user_ids=[m.user_id for m in team.members],
            vibe_query=team.vibe_prompt,
            allow_rewatch=team.allow_rewatch,
            restrict_movie_ids=team.candidate_movie_ids,
            limit=len(team.candidate_movie_ids),
        )
        scored_map = {item["movie"].id: item for item in scored}

        for mid in team.candidate_movie_ids:
            m_obj = movies_map.get(mid)
            if not m_obj:
                continue
            sc = scored_map.get(mid, {})
            candidates_out.append(
                TeamCandidateOut(
                    movie=MovieOut.model_validate(m_obj),
                    team_score=sc.get("team_score", 0.7),
                    min_user_score=sc.get("min_user_score", 0.6),
                    mean_user_score=sc.get("mean_user_score", 0.75),
                    reasons=sc.get("reasons", ["Подходит команде"]),
                    favorite_actor_hits=sc.get("favorite_actor_hits", 0),
                    liked_by_user_ids=likes_by_movie[mid],
                    disliked_by_user_ids=dislikes_by_movie[mid],
                )
            )

    return TeamStateOut(
        id=team.id,
        code=team.code,
        name=team.name,
        host_user_id=team.host_user_id,
        vibe_prompt=team.vibe_prompt,
        allow_rewatch=team.allow_rewatch,
        status=team.status,
        matched_movie=matched_movie,
        members=members_out,
        candidates=candidates_out,
    )


@router.post("/api/teams", response_model=TeamStateOut, status_code=status.HTTP_201_CREATED)
async def create_team(
    payload: TeamCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    code = _generate_team_code()
    team = Team(
        code=code,
        name=payload.name.strip(),
        host_user_id=current_user.id,
        vibe_prompt=payload.vibe_prompt.strip(),
        allow_rewatch=payload.allow_rewatch,
        status="lobby",
    )
    db.add(team)
    await db.flush()

    member = TeamMember(team_id=team.id, user_id=current_user.id)
    db.add(member)
    await db.commit()

    team = await _load_team_by_code(db, code)
    return await _build_team_state(db, team)


@router.post("/api/teams/{code}/join", response_model=TeamStateOut)
async def join_team(
    code: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    team = await _load_team_by_code(db, code)
    already = any(m.user_id == current_user.id for m in team.members)
    if not already:
        db.add(TeamMember(team_id=team.id, user_id=current_user.id))
        await db.commit()
        team = await _load_team_by_code(db, code)

    state = await _build_team_state(db, team)
    await ws_manager.broadcast(team.code, {"type": "team_updated", "state": state.model_dump(mode="json")})
    return state


@router.get("/api/teams/{code}", response_model=TeamStateOut)
async def get_team(
    code: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    team = await _load_team_by_code(db, code)
    return await _build_team_state(db, team)


@router.get("/api/teams/{code}/preview", response_model=TeamPreviewOut)
async def get_team_preview(
    code: str,
    db: AsyncSession = Depends(get_db),
):
    """Публичный экран приглашения: показать комнату до регистрации/входа."""
    team = await _load_team_by_code(db, code)
    host = next(
        (m.user for m in team.members if m.user_id == team.host_user_id), None
    )
    return TeamPreviewOut(
        code=team.code,
        name=team.name,
        host_display_name=host.display_name if host else "Организатор",
        member_count=len(team.members),
        status=team.status,
        vibe_prompt=team.vibe_prompt,
    )


@router.post(
    "/api/teams/{code}/join-guest",
    response_model=GuestJoinResponse,
    status_code=status.HTTP_201_CREATED,
)
async def join_team_as_guest(
    code: str,
    payload: GuestJoinRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Вход в комнату по ссылке без регистрации.

    Создаёт гостевого пользователя, добавляет его в комнату и сразу
    возвращает токен — дальше фронтенд работает как с обычным аккаунтом.
    """
    team = await _load_team_by_code(db, code)
    if len(team.members) >= MAX_TEAM_MEMBERS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="В комнате уже максимум участников",
        )

    guest = await _create_guest_user(db, payload.display_name)
    db.add(TeamMember(team_id=team.id, user_id=guest.id))
    await db.commit()

    team = await _load_team_by_code(db, code)
    state = await _build_team_state(db, team)
    await ws_manager.broadcast(
        team.code, {"type": "team_updated", "state": state.model_dump(mode="json")}
    )

    token = create_access_token(guest.id, guest.username)
    return GuestJoinResponse(
        access_token=token,
        user=UserPublic.model_validate(guest),
        team=state,
    )


@router.post("/api/teams/{code}/generate", response_model=TeamStateOut)
async def generate_team_candidates(
    code: str,
    payload: TeamGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    team = await _load_team_by_code(db, code)
    if not any(m.user_id == current_user.id for m in team.members):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Вы не участник этой комнаты")

    team.vibe_prompt = payload.vibe_prompt.strip()
    team.allow_rewatch = payload.allow_rewatch

    user_ids = [m.user_id for m in team.members]
    ranked = await recommend_for_team(
        db=db,
        user_ids=user_ids,
        vibe_query=team.vibe_prompt,
        allow_rewatch=team.allow_rewatch,
        limit=payload.limit,
    )

    team.candidate_movie_ids = [item["movie"].id for item in ranked]
    team.status = "voting"
    team.matched_movie_id = None

    # Очищаем прошлые голоса при новой генерации
    for v in list(team.votes):
        await db.delete(v)

    await db.commit()
    team = await _load_team_by_code(db, code)
    state = await _build_team_state(db, team)
    await ws_manager.broadcast(team.code, {"type": "team_updated", "state": state.model_dump(mode="json")})
    return state


@router.post("/api/teams/{code}/vote", response_model=TeamStateOut)
async def vote_team_movie(
    code: str,
    payload: TeamVoteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    team = await _load_team_by_code(db, code)
    if not any(m.user_id == current_user.id for m in team.members):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Вы не участник этой комнаты")

    if payload.movie_id not in team.candidate_movie_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Фильм не входит в колоду комнаты")

    existing_vote = next(
        (v for v in team.votes if v.user_id == current_user.id and v.movie_id == payload.movie_id),
        None,
    )
    if existing_vote:
        existing_vote.vote = payload.vote
    else:
        db.add(
            TeamVote(
                team_id=team.id,
                user_id=current_user.id,
                movie_id=payload.movie_id,
                vote=payload.vote,
            )
        )

    await db.flush()
    team = await _load_team_by_code(db, code)

    # Проверяем, лайкнули ли этот фильм ВСЕ участники комнаты
    member_ids = {m.user_id for m in team.members}
    liked_user_ids = {
        v.user_id for v in team.votes if v.movie_id == payload.movie_id and v.vote == "like"
    }
    if member_ids and member_ids.issubset(liked_user_ids):
        team.status = "matched"
        team.matched_movie_id = payload.movie_id

    await db.commit()
    team = await _load_team_by_code(db, code)
    state = await _build_team_state(db, team)
    await ws_manager.broadcast(team.code, {"type": "team_updated", "state": state.model_dump(mode="json")})
    return state


@router.websocket("/ws/teams/{code}")
async def team_websocket(
    websocket: WebSocket,
    code: str,
    token: str = Query(default=""),
):
    if not token:
        await websocket.close(code=4401)
        return
    try:
        decode_access_token(token)
    except HTTPException:
        await websocket.close(code=4401)
        return

    norm_code = code.upper()
    await ws_manager.connect(norm_code, websocket)
    try:
        async with AsyncSessionLocal() as db:
            try:
                team = await _load_team_by_code(db, norm_code)
                state = await _build_team_state(db, team)
                await websocket.send_json({"type": "team_updated", "state": state.model_dump(mode="json")})
            except HTTPException:
                pass
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(norm_code, websocket)
