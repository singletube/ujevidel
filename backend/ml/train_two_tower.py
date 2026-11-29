"""
Скрипт обучения собственной Two-Tower нейросети на PyTorch.
Запуск из папки backend/:
    python -m ml.train_two_tower
"""

import asyncio
import random
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, init_db
from app.models import Movie, UserRating
from ml.device import get_compute_device, get_device_label
from ml.models.two_tower import (
    CRITERIA_ORDER,
    ITEM_EMB_DIM,
    NUM_CRITERIA,
    NUM_NUMERIC_FEATS,
    MovieTwoTowerNet,
    hash_entity,
)
from ml.vibe_encoder import VIBE_DIM, encode_vibe_text

CHECKPOINT_DIR = Path(__file__).resolve().parent / "checkpoints"
CHECKPOINT_PATH = CHECKPOINT_DIR / "two_tower.pt"
MAX_ENTITIES = 24
MAX_HISTORY = 32


def movie_to_tensors(movie: Movie) -> tuple[list[float], list[float], list[int]]:
    """Преобразует ORM-модель фильма в числовые признаки для MovieTower."""
    if movie.vibe_embedding is not None:
        vibe = list(movie.vibe_embedding)
    else:
        text = " ".join(
            [movie.title_ru, movie.title_orig, movie.overview]
            + list(movie.genres or [])
            + list(movie.keywords or [])
        )
        vibe = encode_vibe_text(text)

    year_norm = ((movie.release_year or 2000) - 1960) / 70.0
    runtime_norm = ((movie.runtime_minutes or 110) - 60) / 140.0
    imdb_norm = ((movie.imdb_rating or 7.0) - 5.0) / 5.0
    kp_norm = ((movie.kp_rating or movie.imdb_rating or 7.0) - 5.0) / 5.0

    cp = movie.criteria_profile or {}
    crit_vals = [float(cp.get(c, 0.5)) for c in CRITERIA_ORDER]
    numeric = [year_norm, runtime_norm, imdb_norm, kp_norm] + crit_vals

    entities: list[int] = []
    for g in (movie.genres or [])[:4]:
        entities.append(hash_entity("genre", g))
    for d in (movie.directors or [])[:2]:
        entities.append(hash_entity("director", d))
    for c in (movie.cinematographers or [])[:2]:
        entities.append(hash_entity("cinematographer", c))
    for a in (movie.cast_members or [])[:6]:
        entities.append(hash_entity("actor", a))

    entities = entities[:MAX_ENTITIES]
    while len(entities) < MAX_ENTITIES:
        entities.append(0)

    return vibe, numeric, entities


def rating_to_signal(rating: UserRating) -> tuple[float, list[float]]:
    """Переводит оценку пользователя и теги критериев в сигнал для UserTower."""
    if rating.score is not None:
        sig = (rating.score - 5.5) / 4.5  # [-1, 1]
    elif rating.quick_verdict == "like":
        sig = 0.65
    elif rating.quick_verdict == "dislike":
        sig = -0.65
    else:
        sig = 0.0

    liked = set(rating.liked_criteria or [])
    disliked = set(rating.disliked_criteria or [])
    crit_vec = []
    for c in CRITERIA_ORDER:
        if c in liked:
            crit_vec.append(1.0)
        elif c in disliked:
            crit_vec.append(-1.0)
        else:
            crit_vec.append(0.0)

    # Теги конкретных актеров (actor:<Имя>) не входят в CRITERIA_ORDER,
    # поэтому учитываем их через ближайшие аспекты — «Актерская игра» и «Характеры».
    # Так выбор любимого актера реально влияет на вектор вкуса нейросети.
    actor_liked = any(c.startswith("actor:") for c in liked)
    actor_disliked = any(c.startswith("actor:") for c in disliked)
    if actor_liked or actor_disliked:
        sign = 1.0 if actor_liked else -1.0
        for key in ("acting", "characters"):
            idx = CRITERIA_ORDER.index(key)
            if crit_vec[idx] == 0.0:
                crit_vec[idx] = sign
    return float(max(-1.0, min(1.0, sig))), crit_vec


def _build_synthetic_episodes(
    movies: list[Movie],
    movie_feats: dict[int, tuple[list[float], list[float], list[int]]],
    episodes: int = 240,
) -> list[dict]:
    """
    Генерирует реалистичные учебные эпизоды (похожие по жанрам, режиссерам,
    операторам и вайбу) для предобучения нейросети на холодном старте.
    """
    rng = random.Random(42)
    samples = []
    vibes = {m.id: np.asarray(movie_feats[m.id][0], dtype=np.float32) for m in movies}

    for _ in range(episodes):
        anchor = rng.choice(movies)
        anchor_v = vibes[anchor.id]
        anchor_genres = set(anchor.genres or [])
        anchor_people = set((anchor.directors or []) + (anchor.cinematographers or []) + (anchor.cast_members or []))

        # Оцениваем сходство всех фильмов с выбранным «любимым направлением»
        scored_pool = []
        for m in movies:
            if m.id == anchor.id:
                continue
            sim = float(np.dot(anchor_v, vibes[m.id]))
            g_overlap = len(anchor_genres & set(m.genres or [])) * 0.15
            p_overlap = len(anchor_people & set((m.directors or []) + (m.cinematographers or []) + (m.cast_members or []))) * 0.25
            affinity = sim + g_overlap + p_overlap
            scored_pool.append((affinity, m))

        scored_pool.sort(key=lambda x: x[0], reverse=True)
        positives = [m for _, m in scored_pool[:6]]
        negatives = [m for _, m in scored_pool[-6:]]

        hist_movies = [anchor] + positives[:3] + negatives[:2]
        hist_signals = [0.95, 0.85, 0.75, 0.65, -0.7, -0.8]
        target_pos = rng.choice(positives[3:])
        target_neg = rng.choice(negatives[2:])

        samples.append({"hist": list(zip(hist_movies, hist_signals)), "target": target_pos, "label": 1.0})
        samples.append({"hist": list(zip(hist_movies, hist_signals)), "target": target_neg, "label": 0.0})

    return samples


async def train_and_update_embeddings(db: AsyncSession, epochs: int = 15) -> dict:
    device = get_compute_device()
    movies_res = await db.execute(select(Movie))
    movies = list(movies_res.scalars().all())
    if len(movies) < 10:
        return {"trained": False, "reason": "Недостаточно фильмов в базе", "device": get_device_label()}

    movie_feats = {m.id: movie_to_tensors(m) for m in movies}
    movie_map = {m.id: m for m in movies}

    # Собираем реальные оценки пользователей из БД
    ratings_res = await db.execute(select(UserRating).where(UserRating.status == "watched"))
    all_ratings = list(ratings_res.scalars().all())
    by_user: dict[int, list[UserRating]] = {}
    for r in all_ratings:
        if r.movie_id in movie_map:
            by_user.setdefault(r.user_id, []).append(r)

    real_samples: list[dict] = []
    for uid, u_ratings in by_user.items():
        if len(u_ratings) < 2:
            continue
        for idx, target_r in enumerate(u_ratings):
            hist_rs = [r for j, r in enumerate(u_ratings) if j != idx][:MAX_HISTORY]
            hist_pairs = []
            for hr in hist_rs:
                sig, crit = rating_to_signal(hr)
                hist_pairs.append((movie_map[hr.movie_id], sig, crit))
            t_sig, _ = rating_to_signal(target_r)
            label = 1.0 if t_sig >= 0.1 else 0.0
            real_samples.append({"hist_full": hist_pairs, "target": movie_map[target_r.movie_id], "label": label})

    # Ограничиваем пул для синтетических эпизодов топ-300 фильмами, чтобы не делать O(N^2) на 2500+ фильмах
    top_movies = sorted(
        movies,
        key=lambda m: (m.kp_votes or 0) + (m.imdb_votes or 0),
        reverse=True,
    )[:300]
    synth_samples = _build_synthetic_episodes(top_movies, movie_feats, episodes=180)

    model = MovieTwoTowerNet(emb_dim=ITEM_EMB_DIM).to(device)
    if CHECKPOINT_PATH.exists():
        try:
            state = torch.load(CHECKPOINT_PATH, map_location=device, weights_only=True)
            model.load_state_dict(state)
        except Exception:
            pass

    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    criterion = nn.BCELoss()

    model.train()
    last_loss = 0.0

    # Подготовка тензоров для каждого шага
    all_train_items = synth_samples + real_samples * 3  # Усиливаем вес реальных оценок пользователя
    for epoch in range(epochs):
        random.shuffle(all_train_items)
        total_loss = 0.0
        steps = 0

        # Батчим вручную по 32 примера
        batch_size = 32
        for start in range(0, len(all_train_items), batch_size):
            batch = all_train_items[start : start + batch_size]
            if not batch:
                continue

            t_vibes, t_nums, t_ents, labels = [], [], [], []
            h_vibes, h_nums, h_ents, h_sigs, h_crits, h_masks = [], [], [], [], [], []

            for item in batch:
                tv, tn, te = movie_feats[item["target"].id]
                t_vibes.append(tv)
                t_nums.append(tn)
                t_ents.append(te)
                labels.append(item["label"])

                # История
                if "hist_full" in item:
                    hist_list = item["hist_full"][:MAX_HISTORY]
                else:
                    hist_list = [(m, sig, [0.0] * NUM_CRITERIA) for m, sig in item["hist"]][:MAX_HISTORY]

                hv_row, hn_row, he_row, hs_row, hc_row, hm_row = [], [], [], [], [], []
                for hm_movie, sig, crit in hist_list:
                    mv, mn, me = movie_feats[hm_movie.id]
                    hv_row.append(mv)
                    hn_row.append(mn)
                    he_row.append(me)
                    hs_row.append([sig])
                    hc_row.append(crit)
                    hm_row.append(1.0)

                while len(hv_row) < MAX_HISTORY:
                    hv_row.append([0.0] * VIBE_DIM)
                    hn_row.append([0.0] * NUM_NUMERIC_FEATS)
                    he_row.append([0] * MAX_ENTITIES)
                    hs_row.append([0.0])
                    hc_row.append([0.0] * NUM_CRITERIA)
                    hm_row.append(0.0)

                h_vibes.append(hv_row)
                h_nums.append(hn_row)
                h_ents.append(he_row)
                h_sigs.append(hs_row)
                h_crits.append(hc_row)
                h_masks.append(hm_row)

            B = len(batch)
            t_vibe_t = torch.tensor(t_vibes, dtype=torch.float32, device=device)
            t_num_t = torch.tensor(t_nums, dtype=torch.float32, device=device)
            t_ent_t = torch.tensor(t_ents, dtype=torch.long, device=device)
            label_t = torch.tensor(labels, dtype=torch.float32, device=device)

            h_vibe_t = torch.tensor(h_vibes, dtype=torch.float32, device=device).view(B * MAX_HISTORY, -1)
            h_num_t = torch.tensor(h_nums, dtype=torch.float32, device=device).view(B * MAX_HISTORY, -1)
            h_ent_t = torch.tensor(h_ents, dtype=torch.long, device=device).view(B * MAX_HISTORY, -1)

            h_item_embs = model.encode_movie(h_vibe_t, h_num_t, h_ent_t).view(B, MAX_HISTORY, ITEM_EMB_DIM)
            h_sig_t = torch.tensor(h_sigs, dtype=torch.float32, device=device)
            h_crit_t = torch.tensor(h_crits, dtype=torch.float32, device=device)
            h_mask_t = torch.tensor(h_masks, dtype=torch.float32, device=device)

            preds = model(t_vibe_t, t_num_t, t_ent_t, h_item_embs, h_sig_t, h_crit_t, h_mask_t)
            loss = criterion(preds, label_t)

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

            total_loss += float(loss.item())
            steps += 1

        last_loss = total_loss / max(1, steps)

    # Сохраняем веса и обновляем item_embedding у всех фильмов в PostgreSQL
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), CHECKPOINT_PATH)

    model.eval()
    with torch.no_grad():
        for start in range(0, len(movies), 512):
            chunk = movies[start : start + 512]
            all_v = torch.tensor([movie_feats[m.id][0] for m in chunk], dtype=torch.float32, device=device)
            all_n = torch.tensor([movie_feats[m.id][1] for m in chunk], dtype=torch.float32, device=device)
            all_e = torch.tensor([movie_feats[m.id][2] for m in chunk], dtype=torch.long, device=device)
            embs = model.encode_movie(all_v, all_n, all_e).cpu().numpy()
            for idx, m in enumerate(chunk):
                m.item_embedding = embs[idx].tolist()

    await db.commit()
    return {
        "trained": True,
        "epochs": epochs,
        "final_loss": round(last_loss, 4),
        "movies_updated": len(movies),
        "real_ratings_used": len(all_ratings),
        "device": get_device_label(),
    }


async def _cli_main() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        res = await train_and_update_embeddings(db, epochs=18)
        print("Обучение завершено:", res)


if __name__ == "__main__":
    asyncio.run(_cli_main())
