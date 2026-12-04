"""
Режим «Пара»: постоянный подбор фильмов на двоих.

Пара — это не одноразовая комната, а сохраняемая связка двух аккаунтов.
У неё есть код-приглашение, общая колода кандидатов и голоса «буду / пас».
Подбор использует тот же `recommend_for_team` (Least Misery), но ровно для
двух вкусов, поэтому фильм не должен быть скучен ни одному из партнёров.
"""

import secrets
import string
from collections import defaultdict

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import decode_access_token, get_current_user
from app.database import AsyncSessionLocal, get_db
from app.models import Movie, Pair, PairMember, PairVote, User
from app.notifications import notify_pair_joined, notify_pair_match
from app.schemas import (
    MovieOut,
    PairCandidateOut,
    PairCreateRequest,
    PairGenerateRequest,
    PairMemberOut,
    PairPreviewOut,
    PairStateOut,
    PairVoteRequest,
)
from ml.recommender import recommend_for_team

router = APIRouter(tags=["pairs"])

# Пара — это ровно два человека. Ограничение держим и на уровне API, и в UX.
MAX_PAIR_MEMBERS = 2


class PairConnectionManager:
    """WebSocket-подключения по коду пары."""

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


ws_manager = PairConnectionManager()


def _generate_pair_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


async def _load_pair_by_code(
    db: AsyncSession, code: str, *, for_update: bool = False
) -> Pair:
    stmt = (
        select(Pair)
        .options(selectinload(Pair.members).selectinload(PairMember.user))
        .options(selectinload(Pair.votes))
        .where(Pair.code == code.upper())
        .execution_options(populate_existing=True)
    )
    if for_update:
        stmt = stmt.with_for_update()
    res = await db.execute(stmt)
    pair = res.scalar_one_or_none()
    if pair is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Пара не найдена"
        )
    return pair


async def _load_user_pair(db: AsyncSession, user_id: int) -> Pair | None:
    res = await db.execute(
        select(Pair)
        .join(PairMember, PairMember.pair_id == Pair.id)
        .options(selectinload(Pair.members).selectinload(PairMember.user))
        .options(selectinload(Pair.votes))
        .where(PairMember.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    return res.scalar_one_or_none()


async def _user_in_other_pair(
    db: AsyncSession, user_id: int, pair_id: int
) -> bool:
    res = await db.execute(
        select(PairMember.id).where(
            PairMember.user_id == user_id,
            PairMember.pair_id != pair_id,
        )
    )
    return res.scalar_one_or_none() is not None


async def _build_pair_state(db: AsyncSession, pair: Pair) -> PairStateOut:
    members_out = [
        PairMemberOut(
            user_id=m.user.id,
            username=m.user.username,
            display_name=m.user.display_name,
            avatar_color=m.user.avatar_color,
        )
        for m in pair.members
    ]

    matched_movie = None
    if pair.matched_movie_id:
        m_res = await db.execute(select(Movie).where(Movie.id == pair.matched_movie_id))
        m_obj = m_res.scalar_one_or_none()
        if m_obj:
            matched_movie = MovieOut.model_validate(m_obj)

    candidates_out: list[PairCandidateOut] = []
    if pair.candidate_movie_ids:
        m_res = await db.execute(
            select(Movie).where(Movie.id.in_(pair.candidate_movie_ids))
        )
        movies_map = {m.id: m for m in m_res.scalars().all()}

        likes_by_movie: dict[int, list[int]] = defaultdict(list)
        dislikes_by_movie: dict[int, list[int]] = defaultdict(list)
        for v in pair.votes:
            if v.vote == "like":
                likes_by_movie[v.movie_id].append(v.user_id)
            else:
                dislikes_by_movie[v.movie_id].append(v.user_id)

        scored = await recommend_for_team(
            db=db,
            user_ids=[m.user_id for m in pair.members],
            vibe_query=pair.vibe_prompt,
            allow_rewatch=pair.allow_rewatch,
            restrict_movie_ids=pair.candidate_movie_ids,
            limit=len(pair.candidate_movie_ids),
        )
        scored_map = {item["movie"].id: item for item in scored}

        for mid in pair.candidate_movie_ids:
            m_obj = movies_map.get(mid)
            if not m_obj:
                continue
            sc = scored_map.get(mid, {})
            candidates_out.append(
                PairCandidateOut(
                    movie=MovieOut.model_validate(m_obj),
                    team_score=sc.get("team_score", 0.7),
                    min_user_score=sc.get("min_user_score", 0.6),
                    mean_user_score=sc.get("mean_user_score", 0.75),
                    reasons=sc.get("reasons", ["Подходит вам двоим"]),
                    favorite_actor_hits=sc.get("favorite_actor_hits", 0),
                    liked_by_user_ids=likes_by_movie[mid],
                    disliked_by_user_ids=dislikes_by_movie[mid],
                )
            )

    return PairStateOut(
        id=pair.id,
        code=pair.code,
        name=pair.name,
        created_by_user_id=pair.created_by_user_id,
        vibe_prompt=pair.vibe_prompt,
        allow_rewatch=pair.allow_rewatch,
        status=pair.status,
        matched_movie=matched_movie,
        members=members_out,
        candidates=candidates_out,
    )


async def _broadcast_state(db: AsyncSession, pair: Pair) -> PairStateOut:
    state = await _build_pair_state(db, pair)
    await ws_manager.broadcast(
        pair.code, {"type": "pair_updated", "state": state.model_dump(mode="json")}
    )
    return state


@router.post("/api/pairs", response_model=PairStateOut, status_code=status.HTTP_201_CREATED)
async def create_pair(
    payload: PairCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    existing = await _load_user_pair(db, current_user.id)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Вы уже состоите в паре. Сначала покиньте текущую пару.",
        )

    code = ""
    for _ in range(20):
        candidate = _generate_pair_code()
        res = await db.execute(select(Pair.id).where(Pair.code == candidate))
        if res.scalar_one_or_none() is None:
            code = candidate
            break
    if not code:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Не удалось создать код пары",
        )

    pair = Pair(
        code=code,
        name=payload.name.strip() or "Наша пара",
        created_by_user_id=current_user.id,
        vibe_prompt=payload.vibe_prompt.strip(),
        allow_rewatch=payload.allow_rewatch,
        status="waiting",
    )
    db.add(pair)
    await db.flush()
    db.add(PairMember(pair_id=pair.id, user_id=current_user.id))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Вы уже состоите в паре",
        )

    pair = await _load_pair_by_code(db, code)
    return await _build_pair_state(db, pair)


@router.get("/api/pairs/me", response_model=PairStateOut | None)
async def get_my_pair(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_user_pair(db, current_user.id)
    if pair is None:
        return None
    return await _build_pair_state(db, pair)


@router.get("/api/pairs/{code}/preview", response_model=PairPreviewOut)
async def get_pair_preview(
    code: str,
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_pair_by_code(db, code)
    creator = next(
        (m.user for m in pair.members if m.user_id == pair.created_by_user_id),
        None,
    )
    return PairPreviewOut(
        code=pair.code,
        name=pair.name,
        creator_display_name=creator.display_name if creator else "Партнёр",
        member_count=len(pair.members),
        status=pair.status,
        vibe_prompt=pair.vibe_prompt,
    )


@router.post("/api/pairs/{code}/join", response_model=PairStateOut)
async def join_pair(
    code: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Блокируем строку пары, чтобы два одновременных входа не сделали третьего
    # участника. Уникальный индекс на pair_members.user_id — вторая линия защиты.
    pair = await _load_pair_by_code(db, code, for_update=True)

    already = any(m.user_id == current_user.id for m in pair.members)
    if already:
        return await _build_pair_state(db, pair)

    if await _user_in_other_pair(db, current_user.id, pair.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Вы уже состоите в другой паре",
        )
    if len(pair.members) >= MAX_PAIR_MEMBERS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="В паре уже два участника",
        )

    existing_members = [
        member.user
        for member in pair.members
        if member.user_id != current_user.id
    ]
    db.add(PairMember(pair_id=pair.id, user_id=current_user.id))
    pair.status = "active"
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Вы уже состоите в паре",
        )

    pair = await _load_pair_by_code(db, code)
    background_tasks.add_task(
        notify_pair_joined,
        pair.id,
        pair.name,
        current_user,
        existing_members,
    )
    return await _broadcast_state(db, pair)


@router.get("/api/pairs/{code}", response_model=PairStateOut)
async def get_pair(
    code: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_pair_by_code(db, code)
    if not any(m.user_id == current_user.id for m in pair.members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Вы не участник этой пары",
        )
    return await _build_pair_state(db, pair)


@router.post("/api/pairs/{code}/generate", response_model=PairStateOut)
async def generate_pair_candidates(
    code: str,
    payload: PairGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_pair_by_code(db, code)
    if not any(m.user_id == current_user.id for m in pair.members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Вы не участник этой пары",
        )
    if len(pair.members) < MAX_PAIR_MEMBERS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сначала пригласите второго участника",
        )

    pair.vibe_prompt = payload.vibe_prompt.strip()
    pair.allow_rewatch = payload.allow_rewatch

    ranked = await recommend_for_team(
        db=db,
        user_ids=[m.user_id for m in pair.members],
        vibe_query=pair.vibe_prompt,
        allow_rewatch=pair.allow_rewatch,
        limit=payload.limit,
    )

    pair.candidate_movie_ids = [item["movie"].id for item in ranked]
    pair.status = "active"
    pair.matched_movie_id = None

    for v in list(pair.votes):
        await db.delete(v)

    await db.commit()
    pair = await _load_pair_by_code(db, code)
    return await _broadcast_state(db, pair)


@router.post("/api/pairs/{code}/vote", response_model=PairStateOut)
async def vote_pair_movie(
    code: str,
    payload: PairVoteRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_pair_by_code(db, code)
    if not any(m.user_id == current_user.id for m in pair.members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Вы не участник этой пары",
        )
    if payload.movie_id not in pair.candidate_movie_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Фильм не входит в колоду пары",
        )

    existing_vote = next(
        (
            v
            for v in pair.votes
            if v.user_id == current_user.id and v.movie_id == payload.movie_id
        ),
        None,
    )
    if existing_vote:
        existing_vote.vote = payload.vote
    else:
        db.add(
            PairVote(
                pair_id=pair.id,
                user_id=current_user.id,
                movie_id=payload.movie_id,
                vote=payload.vote,
            )
        )

    await db.flush()
    pair = await _load_pair_by_code(db, code)

    member_ids = {m.user_id for m in pair.members}
    liked_user_ids = {
        v.user_id
        for v in pair.votes
        if v.movie_id == payload.movie_id and v.vote == "like"
    }
    already_matched = (
        pair.status == "matched" and pair.matched_movie_id == payload.movie_id
    )
    new_match = bool(member_ids and member_ids.issubset(liked_user_ids))
    new_match = new_match and not already_matched
    if member_ids and member_ids.issubset(liked_user_ids):
        pair.status = "matched"
        pair.matched_movie_id = payload.movie_id

    matched_movie = await db.get(Movie, payload.movie_id) if new_match else None
    await db.commit()
    pair = await _load_pair_by_code(db, code)
    if new_match and matched_movie is not None:
        background_tasks.add_task(
            notify_pair_match,
            pair.id,
            payload.movie_id,
            matched_movie.title_ru,
            [member.user for member in pair.members],
        )
    return await _broadcast_state(db, pair)


@router.post("/api/pairs/{code}/leave")
async def leave_pair(
    code: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pair = await _load_pair_by_code(db, code, for_update=True)
    membership = next(
        (m for m in pair.members if m.user_id == current_user.id), None
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Вы не участник этой пары",
        )

    remaining = [m for m in pair.members if m.user_id != current_user.id]
    await db.delete(membership)

    if not remaining:
        await db.delete(pair)
        await db.commit()
        await ws_manager.broadcast(
            pair.code, {"type": "pair_dissolved", "code": pair.code}
        )
        return {"status": "left", "dissolved": True}

    # Пара остаётся, но снова ждёт второго участника. Старые кандидаты и
    # голоса относятся к прежнему составу, поэтому сбрасываем их.
    pair.status = "waiting"
    pair.matched_movie_id = None
    pair.candidate_movie_ids = []
    for v in list(pair.votes):
        await db.delete(v)
    if pair.created_by_user_id == current_user.id:
        pair.created_by_user_id = remaining[0].user_id

    await db.commit()
    pair = await _load_pair_by_code(db, code)
    await _broadcast_state(db, pair)
    return {"status": "left", "dissolved": False}


@router.websocket("/ws/pairs/{code}")
async def pair_websocket(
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
                pair = await _load_pair_by_code(db, norm_code)
                state = await _build_pair_state(db, pair)
                await websocket.send_json(
                    {"type": "pair_updated", "state": state.model_dump(mode="json")}
                )
            except HTTPException:
                pass
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(norm_code, websocket)
