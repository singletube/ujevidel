import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import init_db
from app.routers import (
    actors,
    admin,
    auth,
    imports,
    movies,
    pairs,
    recommendations,
    referrals,
    subscriptions,
    teams,
    telegram,
)
from ml.vibe_encoder import hf_vibe_active


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    # HF-модель грузится несколько секунд. Прогреваем её в фоне, чтобы
    # первый поиск по вайбу не ждал загрузку энкодера.
    warmup = asyncio.create_task(asyncio.to_thread(hf_vibe_active))
    try:
        yield
    finally:
        warmup.cancel()


app = FastAPI(
    title="УжеВидел API",
    description="Личный трекер фильмов, своя PyTorch нейросеть вкусов, вайб-поиск и подбор для тимы",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(movies.router)
app.include_router(imports.router)
app.include_router(actors.router)
app.include_router(recommendations.router)
app.include_router(teams.router)
app.include_router(pairs.router)
app.include_router(subscriptions.router)
app.include_router(referrals.router)
app.include_router(admin.router)
app.include_router(telegram.router)


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "ujevidel-api"}
