"""
Скрипт обучения собственной Two-Tower нейросети на PyTorch.
Запуск из папки backend/:
    python -m ml.train_two_tower
"""

import asyncio
import copy
import logging
import math
import random
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, init_db
from app.models import Movie, UserRating
from ml.device import get_compute_device, get_device_label
from ml.features import (
    compute_person_weights_from_pairs,
    heuristic_taste_score,
    preference_pair,
    preference_signal,
    rating_to_signal,
    soft_label as _soft_label,
)
from ml.movielens import build_pretrain_samples, load_dataset
from ml.models.two_tower import (
    CRITERIA_ORDER,
    ITEM_EMB_DIM,
    NUM_CRITERIA,
    NUM_NUMERIC_FEATS,
    MovieTwoTowerNet,
    hash_entity,
)
from ml.ranker import (
    RANKER_CHECKPOINT,
    RANKER_FEATURES,
    RankerNet,
    build_ranker_features,
)
from ml.vibe_encoder import VIBE_DIM, encode_vibe_text

CHECKPOINT_DIR = Path(__file__).resolve().parent / "checkpoints"
CHECKPOINT_PATH = CHECKPOINT_DIR / "two_tower.pt"
PRETRAINED_CHECKPOINT_PATH = CHECKPOINT_DIR / "two_tower_pretrained.pt"
MAX_ENTITIES = 24
MAX_HISTORY = 32

logger = logging.getLogger(__name__)


def _clip01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def movie_to_tensors(
    movie: Movie,
) -> tuple[list[float], list[float], list[int], list[int]]:
    """Преобразует ORM-модель фильма в признаки для MovieTower.

    Возвращает (vibe, numeric, entity_ids, entity_types).
    entity_types: 0 — padding, 1 — жанр, 2 — режиссер, 3 — оператор, 4 — актер.
    """
    if movie.vibe_embedding is not None:
        vibe = list(movie.vibe_embedding)
    else:
        text = " ".join(
            [movie.title_ru, movie.title_orig, movie.overview]
            + list(movie.genres or [])
            + list(movie.keywords or [])
        )
        vibe = encode_vibe_text(text)

    # Клиппинг защищает от выбросов (фильмы до 1960, сериалы на 300 минут и т.п.).
    year_norm = _clip01(((movie.release_year or 2000) - 1960) / 70.0)
    runtime_norm = _clip01(((movie.runtime_minutes or 110) - 60) / 140.0)
    imdb_norm = _clip01(((movie.imdb_rating or 7.0) - 5.0) / 5.0)
    kp_norm = _clip01(((movie.kp_rating or movie.imdb_rating or 7.0) - 5.0) / 5.0)
    # log1p сжимает длинный хвост популярности и даёт модели признак уверенности рейтинга.
    imdb_votes_norm = _clip01(math.log1p(movie.imdb_votes or 0) / 15.0)
    kp_votes_norm = _clip01(math.log1p(movie.kp_votes or 0) / 15.0)

    cp = movie.criteria_profile or {}
    crit_vals = [float(cp.get(c, 0.5)) for c in CRITERIA_ORDER]
    numeric = [
        year_norm,
        runtime_norm,
        imdb_norm,
        kp_norm,
        imdb_votes_norm,
        kp_votes_norm,
    ] + crit_vals

    entities: list[int] = []
    entity_types: list[int] = []

    def add(prefix: str, name: str, type_id: int) -> None:
        entities.append(hash_entity(prefix, name))
        entity_types.append(type_id)

    for g in (movie.genres or [])[:4]:
        add("genre", g, 1)
    for d in (movie.directors or [])[:2]:
        add("director", d, 2)
    for c in (movie.cinematographers or [])[:2]:
        add("cinematographer", c, 3)
    for a in (movie.cast_members or [])[:6]:
        add("actor", a, 4)

    entities = entities[:MAX_ENTITIES]
    entity_types = entity_types[:MAX_ENTITIES]
    while len(entities) < MAX_ENTITIES:
        entities.append(0)
        entity_types.append(0)

    return vibe, numeric, entities, entity_types


def _profile_to_crit(movie: Movie, sign: float = 1.0) -> list[float]:
    """Строит вектор критериев из профиля фильма — для синтетических историй.

    Без этого criteria-attention учился только на реальных оценках, а синтетика
    всегда приходила с нулями.
    """
    cp = movie.criteria_profile or {}
    crit: list[float] = []
    for key in CRITERIA_ORDER:
        value = float(cp.get(key, 0.5))
        if value >= 0.8:
            crit.append(sign)
        elif value <= 0.3:
            crit.append(-sign)
        else:
            crit.append(0.0)
    return crit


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

        # Жёсткие негативы: тот же жанр, но низкое сходство по вайбу/персонам.
        # На самых дальних фильмах модель училась слишком легко.
        hard_pool = [m for _, m in scored_pool if anchor_genres & set(m.genres or [])]
        rng.shuffle(hard_pool)
        negatives: list[Movie] = []
        seen_neg = {anchor.id}
        for m in hard_pool + [m for _, m in scored_pool[-6:]]:
            if m.id not in seen_neg:
                negatives.append(m)
                seen_neg.add(m.id)
            if len(negatives) >= 6:
                break

        hist_movies = [anchor] + positives[:3] + negatives[:2]
        hist_signals = [0.95, 0.85, 0.75, 0.65, -0.7, -0.8]
        hist_pairs = [
            (m, sig, _profile_to_crit(m, 1.0 if sig > 0 else -1.0))
            for m, sig in zip(hist_movies, hist_signals)
        ]
        target_pos = rng.choice(positives[3:])
        target_neg = rng.choice(negatives[2:])

        samples.append({"hist": hist_pairs, "target": target_pos, "label": 0.9})
        samples.append({"hist": hist_pairs, "target": target_neg, "label": 0.1})

    return samples


def _set_seed(seed: int = 42) -> None:
    """Фиксируем все генераторы, чтобы обучение было воспроизводимым."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _auc(y_true: list[float], y_score: list[float]) -> float:
    """ROC-AUC с корректной обработкой одинаковых скоров."""
    y_true_arr = np.asarray(y_true, dtype=np.float32)
    y_score_arr = np.asarray(y_score, dtype=np.float32)
    pos = y_true_arr >= 0.5
    n_pos = int(pos.sum())
    n_neg = int(len(y_true_arr) - n_pos)
    if n_pos == 0 or n_neg == 0:
        return 0.0

    order = np.argsort(y_score_arr, kind="mergesort")
    sorted_scores = y_score_arr[order]
    ranks = np.empty(len(y_score_arr), dtype=np.float64)
    i = 0
    while i < len(sorted_scores):
        j = i
        while j + 1 < len(sorted_scores) and sorted_scores[j + 1] == sorted_scores[i]:
            j += 1
        avg_rank = (i + j + 2) / 2.0  # 1-based средний ранг для группы равных скоров
        ranks[order[i : j + 1]] = avg_rank
        i = j + 1

    sum_pos = float(ranks[pos].sum())
    return (sum_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def _ndcg_at_k(labels: list[float], scores: list[float], k: int = 10) -> float:
    if not labels:
        return 0.0
    labels_arr = np.asarray(labels, dtype=np.float64)
    scores_arr = np.asarray(scores, dtype=np.float64)
    order = np.argsort(scores_arr)[::-1][:k]
    gains = labels_arr[order]
    discounts = 1.0 / np.log2(np.arange(2, len(gains) + 2))
    dcg = float((gains * discounts).sum())

    ideal = np.sort(labels_arr)[::-1][:k]
    ideal_discounts = 1.0 / np.log2(np.arange(2, len(ideal) + 2))
    idcg = float((ideal * ideal_discounts).sum())
    return dcg / idcg if idcg > 0 else 0.0


def _history_tensors(
    hist_pairs: list[tuple[Movie, float, list[float]]],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> tuple[
    torch.Tensor,
    torch.Tensor,
    torch.Tensor,
    torch.Tensor,
    torch.Tensor,
    torch.Tensor,
    torch.Tensor,
]:
    h_vibes, h_nums, h_ents, h_types, h_sigs, h_crits, h_masks = [], [], [], [], [], [], []
    for hm_movie, sig, crit in hist_pairs[:MAX_HISTORY]:
        mv, mn, me, mt = movie_feats[hm_movie.id]
        h_vibes.append(mv)
        h_nums.append(mn)
        h_ents.append(me)
        h_types.append(mt)
        h_sigs.append([sig])
        h_crits.append(crit)
        h_masks.append(1.0)

    while len(h_vibes) < MAX_HISTORY:
        h_vibes.append([0.0] * VIBE_DIM)
        h_nums.append([0.0] * NUM_NUMERIC_FEATS)
        h_ents.append([0] * MAX_ENTITIES)
        h_types.append([0] * MAX_ENTITIES)
        h_sigs.append([0.0])
        h_crits.append([0.0] * NUM_CRITERIA)
        h_masks.append(0.0)

    return (
        torch.tensor([h_vibes], dtype=torch.float32, device=device),
        torch.tensor([h_nums], dtype=torch.float32, device=device),
        torch.tensor([h_ents], dtype=torch.long, device=device),
        torch.tensor([h_sigs], dtype=torch.float32, device=device),
        torch.tensor([h_crits], dtype=torch.float32, device=device),
        torch.tensor([h_masks], dtype=torch.float32, device=device),
        torch.tensor([h_types], dtype=torch.long, device=device),
    )


def _user_vector(
    model: MovieTwoTowerNet,
    hist_pairs: list[tuple[Movie, float, list[float]]],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> torch.Tensor:
    h_vibe, h_num, h_ent, h_sig, h_crit, h_mask, h_type = _history_tensors(
        hist_pairs, movie_feats, device
    )
    with torch.no_grad():
        h_item_embs = model.encode_movie(
            h_vibe.view(MAX_HISTORY, -1),
            h_num.view(MAX_HISTORY, -1),
            h_ent.view(MAX_HISTORY, -1),
            h_type.view(MAX_HISTORY, -1),
        ).view(1, MAX_HISTORY, ITEM_EMB_DIM)
        return model.encode_user(h_item_embs, h_sig, h_crit, h_mask)[0]


def _item_vector(
    model: MovieTwoTowerNet,
    movie: Movie,
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> torch.Tensor:
    v, n, e, et = movie_feats[movie.id]
    with torch.no_grad():
        return model.encode_movie(
            torch.tensor([v], dtype=torch.float32, device=device),
            torch.tensor([n], dtype=torch.float32, device=device),
            torch.tensor([e], dtype=torch.long, device=device),
            torch.tensor([et], dtype=torch.long, device=device),
        )[0]


def _evaluate(
    model: MovieTwoTowerNet,
    val_groups: dict[int, tuple[list[tuple[Movie, float, list[float]]], list[tuple[Movie, float]]]],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> dict:
    """Считает AUC и NDCG@10 на отложенных (более поздних) оценках пользователей."""
    model.eval()
    all_labels: list[float] = []
    all_scores: list[float] = []
    ndcgs: list[float] = []

    with torch.no_grad():
        for hist_pairs, targets in val_groups.values():
            if not targets:
                continue
            user_vec = _user_vector(model, hist_pairs, movie_feats, device)
            labels: list[float] = []
            scores: list[float] = []
            for movie, label in targets:
                item_vec = _item_vector(model, movie, movie_feats, device)
                score = float(torch.sigmoid(model.logit_scale * torch.dot(user_vec, item_vec)).item())
                labels.append(label)
                scores.append(score)
            all_labels.extend(labels)
            all_scores.extend(scores)
            ndcgs.append(_ndcg_at_k(labels, scores, k=10))

    model.train()
    return {
        "auc": round(_auc(all_labels, all_scores), 4) if all_labels else 0.0,
        "ndcg10": round(float(np.mean(ndcgs)), 4) if ndcgs else 0.0,
        "samples": len(all_labels),
    }


def _neural_score(
    model: MovieTwoTowerNet,
    user_vec: torch.Tensor,
    item_vec: torch.Tensor,
) -> float:
    with torch.no_grad():
        logit = model.logit_scale * torch.dot(user_vec, item_vec)
        return float(torch.sigmoid(logit).item())


def _ranker_sample_features(
    model: MovieTwoTowerNet,
    movie: Movie,
    hist_pairs: list[tuple[Movie, float, list[float]]],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> list[float]:
    weights = compute_person_weights_from_pairs(hist_pairs)
    neural = 0.5
    if hist_pairs:
        user_vec = _user_vector(model, hist_pairs, movie_feats, device)
        item_vec = _item_vector(model, movie, movie_feats, device)
        neural = _neural_score(model, user_vec, item_vec)
    return build_ranker_features(movie, neural, weights)


def _build_ranker_rows(
    model: MovieTwoTowerNet,
    samples: list[dict],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> list[tuple[list[float], float]]:
    rows: list[tuple[list[float], float]] = []
    for item in samples:
        hist_pairs = item.get("hist_full") or item.get("hist") or []
        features = _ranker_sample_features(
            model, item["target"], hist_pairs, movie_feats, device
        )
        rows.append((features, float(item["label"])))
    return rows


def _build_ranker_val_entries(
    model: MovieTwoTowerNet,
    val_groups: dict[
        int,
        tuple[
            list[tuple[Movie, float, list[float]]],
            list[tuple[Movie, float]],
        ],
    ],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
) -> list[dict]:
    entries: list[dict] = []
    for uid, (hist_pairs, targets) in val_groups.items():
        if not targets:
            continue
        weights = compute_person_weights_from_pairs(hist_pairs)
        user_vec = (
            _user_vector(model, hist_pairs, movie_feats, device) if hist_pairs else None
        )
        for movie, label in targets:
            neural = 0.5
            if user_vec is not None:
                item_vec = _item_vector(model, movie, movie_feats, device)
                neural = _neural_score(model, user_vec, item_vec)
            entries.append(
                {
                    "group": uid,
                    "features": build_ranker_features(movie, neural, weights),
                    "neural": neural,
                    "weights": weights,
                    "movie": movie,
                    "label": label,
                }
            )
    return entries


def _evaluate_ranker(
    ranker: RankerNet,
    entries: list[dict],
    device: torch.device,
) -> dict:
    if not entries:
        return {
            "auc": 0.0,
            "ndcg10": 0.0,
            "heuristic_auc": 0.0,
            "heuristic_ndcg10": 0.0,
            "samples": 0,
        }

    ranker.eval()
    labels: list[float] = []
    ranker_scores: list[float] = []
    heuristic_scores: list[float] = []
    groups: dict[int, tuple[list[float], list[float], list[float]]] = defaultdict(
        lambda: ([], [], [])
    )

    with torch.no_grad():
        for entry in entries:
            x = torch.tensor(
                [entry["features"]], dtype=torch.float32, device=device
            )
            ranker_score = float(torch.sigmoid(ranker(x)).item())
            heuristic_score = heuristic_taste_score(
                entry["movie"], entry["neural"], entry["weights"]
            )

            label = float(entry["label"])
            labels.append(label)
            ranker_scores.append(ranker_score)
            heuristic_scores.append(heuristic_score)

            group_labels, group_ranker, group_heuristic = groups[entry["group"]]
            group_labels.append(label)
            group_ranker.append(ranker_score)
            group_heuristic.append(heuristic_score)

    ranker_ndcg = [_ndcg_at_k(g[0], g[1], k=10) for g in groups.values()]
    heuristic_ndcg = [_ndcg_at_k(g[0], g[2], k=10) for g in groups.values()]
    return {
        "auc": round(_auc(labels, ranker_scores), 4),
        "ndcg10": round(float(np.mean(ranker_ndcg)), 4) if ranker_ndcg else 0.0,
        "heuristic_auc": round(_auc(labels, heuristic_scores), 4),
        "heuristic_ndcg10": round(float(np.mean(heuristic_ndcg)), 4) if heuristic_ndcg else 0.0,
        "samples": len(labels),
    }


def _train_ranker(
    model: MovieTwoTowerNet,
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    real_samples: list[dict],
    synth_samples: list[dict],
    val_groups: dict,
    device: torch.device,
    epochs: int = 50,
) -> dict:
    """Обучает MLP-ранкер на тех же признаках, что использует инференс."""
    real_rows = _build_ranker_rows(model, real_samples, movie_feats, device)
    synth_rows = _build_ranker_rows(model, synth_samples, movie_feats, device)
    if not real_rows and not synth_rows:
        return {"trained": False, "reason": "Недостаточно данных для ранкера"}

    # Реальные оценки важнее синтетики — как и при обучении двух башен.
    train_rows = synth_rows + real_rows * 3
    val_entries = _build_ranker_val_entries(model, val_groups, movie_feats, device)

    ranker = RankerNet(in_dim=len(RANKER_FEATURES)).to(device)
    optimizer = torch.optim.AdamW(ranker.parameters(), lr=1e-3, weight_decay=1e-4)
    criterion = nn.BCEWithLogitsLoss()

    best_state = copy.deepcopy(ranker.state_dict())
    best_auc = -1.0
    best_metrics: dict | None = None
    stale = 0
    patience = 8
    history: list[dict] = []
    last_loss = 0.0

    batch_size = 64
    for epoch in range(epochs):
        ranker.train()
        random.shuffle(train_rows)
        total_loss = 0.0
        steps = 0

        for start in range(0, len(train_rows), batch_size):
            batch = train_rows[start : start + batch_size]
            if not batch:
                continue
            x = torch.tensor(
                [row[0] for row in batch], dtype=torch.float32, device=device
            )
            y = torch.tensor(
                [row[1] for row in batch], dtype=torch.float32, device=device
            )
            loss = criterion(ranker(x), y)
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(ranker.parameters(), max_norm=5.0)
            optimizer.step()
            total_loss += float(loss.item())
            steps += 1

        last_loss = total_loss / max(1, steps)
        if val_entries:
            metrics = _evaluate_ranker(ranker, val_entries, device)
            history.append(
                {
                    "epoch": epoch + 1,
                    "loss": round(last_loss, 4),
                    "ranker_auc": metrics["auc"],
                    "heuristic_auc": metrics["heuristic_auc"],
                }
            )
            if metrics["samples"] > 0 and metrics["auc"] > best_auc:
                best_auc = metrics["auc"]
                best_metrics = metrics
                best_state = copy.deepcopy(ranker.state_dict())
                stale = 0
            else:
                stale += 1
                if stale >= patience:
                    break
        else:
            history.append({"epoch": epoch + 1, "loss": round(last_loss, 4)})

    if val_entries and best_metrics is not None:
        ranker.load_state_dict(best_state)
    elif val_entries:
        best_metrics = _evaluate_ranker(ranker, val_entries, device)

    enabled = True
    if best_metrics and best_metrics["samples"] > 0:
        # Если ранкер заметно хуже ручного блендинга на отложенной выборке,
        # оставляем его выключенным: рекомендации продолжат работать на фоллбэке.
        enabled = best_metrics["auc"] >= best_metrics["heuristic_auc"] - 0.05

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "state_dict": ranker.state_dict(),
        "features": list(RANKER_FEATURES),
        "enabled": enabled,
        "val_auc": best_metrics["auc"] if best_metrics else None,
        "heuristic_val_auc": best_metrics["heuristic_auc"] if best_metrics else None,
        "val_ndcg10": best_metrics["ndcg10"] if best_metrics else None,
        "heuristic_val_ndcg10": best_metrics["heuristic_ndcg10"] if best_metrics else None,
        "val_samples": best_metrics["samples"] if best_metrics else 0,
        "train_samples": len(train_rows),
        "epochs": len(history),
    }
    torch.save(payload, RANKER_CHECKPOINT)
    return {"trained": True, **{k: v for k, v in payload.items() if k != "state_dict"}}


def _train_epoch(
    model: MovieTwoTowerNet,
    samples: list[dict],
    movie_feats: dict[int, tuple[list[float], list[float], list[int], list[int]]],
    device: torch.device,
    optimizer: torch.optim.Optimizer,
    criterion: nn.Module,
    *,
    batch_size: int = 32,
    max_history: int = MAX_HISTORY,
) -> float:
    """Один проход по эпизодам (история + цель). Общий для претрейна и файнтюна."""
    random.shuffle(samples)
    model.train()
    total_loss = 0.0
    steps = 0

    for start in range(0, len(samples), batch_size):
        batch = samples[start : start + batch_size]
        if not batch:
            continue

        t_vibes, t_nums, t_ents, t_types, labels = [], [], [], [], []
        h_vibes, h_nums, h_ents, h_types, h_sigs, h_crits, h_masks = [], [], [], [], [], [], []

        for item in batch:
            tv, tn, te, tt = movie_feats[item["target"].id]
            t_vibes.append(tv)
            t_nums.append(tn)
            t_ents.append(te)
            t_types.append(tt)
            labels.append(item["label"])

            hist_list = item.get("hist_full") or item.get("hist") or []
            hv_row, hn_row, he_row, ht_row, hs_row, hc_row, hm_row = [], [], [], [], [], [], []
            for hm_movie, sig, crit in hist_list[:max_history]:
                mv, mn, me, mt = movie_feats[hm_movie.id]
                hv_row.append(mv)
                hn_row.append(mn)
                he_row.append(me)
                ht_row.append(mt)
                hs_row.append([sig])
                hc_row.append(crit)
                hm_row.append(1.0)

            while len(hv_row) < max_history:
                hv_row.append([0.0] * VIBE_DIM)
                hn_row.append([0.0] * NUM_NUMERIC_FEATS)
                he_row.append([0] * MAX_ENTITIES)
                ht_row.append([0] * MAX_ENTITIES)
                hs_row.append([0.0])
                hc_row.append([0.0] * NUM_CRITERIA)
                hm_row.append(0.0)

            h_vibes.append(hv_row)
            h_nums.append(hn_row)
            h_ents.append(he_row)
            h_types.append(ht_row)
            h_sigs.append(hs_row)
            h_crits.append(hc_row)
            h_masks.append(hm_row)

        B = len(batch)
        t_vibe_t = torch.tensor(t_vibes, dtype=torch.float32, device=device)
        t_num_t = torch.tensor(t_nums, dtype=torch.float32, device=device)
        t_ent_t = torch.tensor(t_ents, dtype=torch.long, device=device)
        t_type_t = torch.tensor(t_types, dtype=torch.long, device=device)
        label_t = torch.tensor(labels, dtype=torch.float32, device=device)

        h_vibe_t = torch.tensor(h_vibes, dtype=torch.float32, device=device).view(B * max_history, -1)
        h_num_t = torch.tensor(h_nums, dtype=torch.float32, device=device).view(B * max_history, -1)
        h_ent_t = torch.tensor(h_ents, dtype=torch.long, device=device).view(B * max_history, -1)
        h_type_t = torch.tensor(h_types, dtype=torch.long, device=device).view(B * max_history, -1)

        h_item_embs = model.encode_movie(h_vibe_t, h_num_t, h_ent_t, h_type_t).view(
            B, max_history, ITEM_EMB_DIM
        )
        h_sig_t = torch.tensor(h_sigs, dtype=torch.float32, device=device)
        h_crit_t = torch.tensor(h_crits, dtype=torch.float32, device=device)
        h_mask_t = torch.tensor(h_masks, dtype=torch.float32, device=device)

        logits = model.score_logits(
            t_vibe_t,
            t_num_t,
            t_ent_t,
            h_item_embs,
            h_sig_t,
            h_crit_t,
            h_mask_t,
            t_type_t,
        )
        loss = criterion(logits, label_t)

        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=5.0)
        optimizer.step()

        total_loss += float(loss.item())
        steps += 1

    return total_loss / max(1, steps)


async def pretrain_on_movielens(
    db: AsyncSession,
    *,
    epochs: int = 5,
    max_samples: int = 20000,
    max_history: int = 16,
    batch_size: int = 64,
) -> dict:
    """
    Предобучает Two-Tower на реальных оценках MovieLens.

    Фильмы MovieLens не добавляются в базу: они сопоставляются с нашими
    фильмами по названию и году, а оценки превращаются в эпизоды
    «история пользователя -> целевой фильм». Результат сохраняется в
    two_tower_pretrained.pt, откуда его подхватывает обычное обучение.
    """
    _set_seed(42)
    device = get_compute_device()

    movies_res = await db.execute(select(Movie))
    movies = list(movies_res.scalars().all())
    if len(movies) < 10:
        return {
            "trained": False,
            "reason": "Недостаточно фильмов в базе",
            "device": get_device_label(),
        }

    movie_feats = {m.id: movie_to_tensors(m) for m in movies}

    try:
        dataset = load_dataset()
    except Exception as exc:
        logger.warning("MovieLens недоступен: %s", exc)
        return {
            "trained": False,
            "reason": f"MovieLens недоступен: {exc}",
            "device": get_device_label(),
        }

    samples, pretrain_val_groups, dataset_stats = build_pretrain_samples(
        movies,
        dataset,
        max_history=max_history,
        max_samples=max_samples,
    )
    if not samples:
        return {
            "trained": False,
            "reason": "Не удалось сопоставить оценки MovieLens с фильмами базы",
            "dataset": dataset_stats,
            "device": get_device_label(),
        }

    model = MovieTwoTowerNet(emb_dim=ITEM_EMB_DIM).to(device)
    started_from = "scratch"
    for path, label in (
        (PRETRAINED_CHECKPOINT_PATH, "pretrained"),
        (CHECKPOINT_PATH, "fine_tuned"),
    ):
        if not path.exists():
            continue
        try:
            state = torch.load(path, map_location=device, weights_only=True)
            model.load_state_dict(state)
            started_from = label
            break
        except Exception:
            continue

    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=max(1, epochs)
    )
    criterion = nn.BCEWithLogitsLoss()

    history: list[dict] = []
    best_state = copy.deepcopy(model.state_dict())
    best_metrics: dict | None = None
    best_auc = -1.0
    for epoch in range(epochs):
        loss = _train_epoch(
            model,
            samples,
            movie_feats,
            device,
            optimizer,
            criterion,
            batch_size=batch_size,
            max_history=max_history,
        )
        scheduler.step()
        entry = {"epoch": epoch + 1, "loss": round(loss, 4)}
        if pretrain_val_groups:
            metrics = _evaluate(model, pretrain_val_groups, movie_feats, device)
            entry.update(metrics)
            if metrics["samples"] > 0 and metrics["auc"] > best_auc:
                best_auc = metrics["auc"]
                best_metrics = metrics
                best_state = copy.deepcopy(model.state_dict())
        history.append(entry)
        logger.info(
            "MovieLens-претрейн, эпоха %s/%s: loss=%.4f auc=%s",
            epoch + 1,
            epochs,
            loss,
            entry.get("auc"),
        )

    if best_metrics is not None:
        model.load_state_dict(best_state)

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), PRETRAINED_CHECKPOINT_PATH)

    return {
        "trained": True,
        "epochs": epochs,
        "started_from": started_from,
        "checkpoint": str(PRETRAINED_CHECKPOINT_PATH),
        "dataset": dataset_stats,
        "val_auc": best_metrics["auc"] if best_metrics else None,
        "val_ndcg10": best_metrics["ndcg10"] if best_metrics else None,
        "val_samples": best_metrics["samples"] if best_metrics else 0,
        "history": history,
        "device": get_device_label(),
    }


async def train_and_update_embeddings(db: AsyncSession, epochs: int = 18) -> dict:
    _set_seed(42)
    device = get_compute_device()
    movies_res = await db.execute(select(Movie))
    movies = list(movies_res.scalars().all())
    if len(movies) < 10:
        return {"trained": False, "reason": "Недостаточно фильмов в базе", "device": get_device_label()}

    movie_feats = {m.id: movie_to_tensors(m) for m in movies}
    movie_map = {m.id: m for m in movies}

    # Собираем реальные оценки и «Буду смотреть» как слабые позитивы.
    # Сортируем по времени: старые -> новые, чтобы валидация была на самых
    # поздних оценках (честный time-based split).
    ratings_res = await db.execute(
        select(UserRating)
        .where(UserRating.status.in_(("watched", "watchlist")))
        .order_by(UserRating.updated_at.asc(), UserRating.id.asc())
    )
    all_ratings = list(ratings_res.scalars().all())
    by_user: dict[int, list[UserRating]] = {}
    for r in all_ratings:
        if r.movie_id in movie_map:
            by_user.setdefault(r.user_id, []).append(r)
    for uid in by_user:
        by_user[uid].sort(key=lambda r: (r.updated_at, r.id))

    train_by_user: dict[int, list[UserRating]] = {}
    val_groups: dict[int, tuple[list[tuple[Movie, float, list[float]]], list[tuple[Movie, float]]]] = {}
    for uid, u_ratings in by_user.items():
        if len(u_ratings) >= 5:
            n_val = max(1, int(round(len(u_ratings) * 0.2)))
            train_rs = u_ratings[:-n_val]
            val_rs = u_ratings[-n_val:]
        else:
            train_rs = u_ratings
            val_rs = []
        train_by_user[uid] = train_rs

        if val_rs and train_rs:
            hist_pairs = []
            for hr in train_rs[-MAX_HISTORY:]:
                sig, crit = preference_pair(hr)
                hist_pairs.append((movie_map[hr.movie_id], sig, crit))
            targets = []
            for vr in val_rs:
                targets.append(
                    (movie_map[vr.movie_id], _soft_label(preference_signal(vr)))
                )
            val_groups[uid] = (hist_pairs, targets)

    # Leave-one-out по тренировочной части: мягкие цели вместо жёсткого порога 0/1.
    real_samples: list[dict] = []
    for uid, u_ratings in train_by_user.items():
        if len(u_ratings) < 2:
            continue
        for idx, target_r in enumerate(u_ratings):
            hist_rs = [r for j, r in enumerate(u_ratings) if j != idx][-MAX_HISTORY:]
            hist_pairs = []
            for hr in hist_rs:
                sig, crit = preference_pair(hr)
                hist_pairs.append((movie_map[hr.movie_id], sig, crit))
            t_sig = preference_signal(target_r)
            real_samples.append(
                {
                    "hist_full": hist_pairs,
                    "hist_ratings": hist_rs,
                    "target": movie_map[target_r.movie_id],
                    "target_rating": target_r,
                    "label": _soft_label(t_sig),
                }
            )

    # Ограничиваем пул для синтетических эпизодов топ-300 фильмами, чтобы не делать O(N^2) на 2500+ фильмах
    top_movies = sorted(
        movies,
        key=lambda m: (m.kp_votes or 0) + (m.imdb_votes or 0),
        reverse=True,
    )[:300]
    synth_samples = _build_synthetic_episodes(top_movies, movie_feats, episodes=180)

    model = MovieTwoTowerNet(emb_dim=ITEM_EMB_DIM).to(device)
    initialized_from = "scratch"
    # MovieLens-претрейн — база для файнтюна. Если его нет, продолжаем
    # с прошлого чекпоинта (прежнее поведение).
    for path, label in (
        (PRETRAINED_CHECKPOINT_PATH, "movielens_pretrain"),
        (CHECKPOINT_PATH, "previous_checkpoint"),
    ):
        if not path.exists():
            continue
        try:
            state = torch.load(path, map_location=device, weights_only=True)
            model.load_state_dict(state)
            initialized_from = label
            break
        except Exception:
            continue

    # После претрейна нужен меньший шаг, чтобы не разрушить общие вкусы.
    learning_rate = 3e-4 if initialized_from == "movielens_pretrain" else 2e-3
    # Насколько претрейн уже угадывает реальные оценки до файнтюна.
    zero_shot_metrics = (
        _evaluate(model, val_groups, movie_feats, device)
        if val_groups and initialized_from == "movielens_pretrain"
        else None
    )

    # Реальные оценки весим сильнее синтетики. После MovieLens-претрейна
    # синтетика почти не нужна: она лишь размывает сигнал пользователя.
    if initialized_from == "movielens_pretrain":
        all_train_items = synth_samples[:40] + real_samples * 5
        effective_epochs = min(epochs, 10)
    else:
        all_train_items = synth_samples + real_samples * 3
        effective_epochs = epochs

    optimizer = torch.optim.AdamW(
        model.parameters(), lr=learning_rate, weight_decay=1e-4
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=max(1, effective_epochs)
    )
    criterion = nn.BCEWithLogitsLoss()

    model.train()
    last_loss = 0.0
    # Претрейн — тоже кандидат: если файнтюн не улучшает реальную
    # валидацию, оставляем исходные веса, а не деградируем.
    best_state = copy.deepcopy(model.state_dict())
    best_metrics: dict | None = zero_shot_metrics
    best_auc = zero_shot_metrics["auc"] if zero_shot_metrics else -1.0
    best_epoch = 0
    stale = 0
    patience = 4
    history: list[dict] = []

    for epoch in range(effective_epochs):
        last_loss = _train_epoch(
            model,
            all_train_items,
            movie_feats,
            device,
            optimizer,
            criterion,
            batch_size=32,
        )
        scheduler.step()

        if val_groups:
            metrics = _evaluate(model, val_groups, movie_feats, device)
            history.append({"epoch": epoch + 1, "loss": round(last_loss, 4), **metrics})
            if metrics["samples"] > 0 and metrics["auc"] > best_auc:
                best_auc = metrics["auc"]
                best_metrics = metrics
                best_epoch = epoch + 1
                best_state = copy.deepcopy(model.state_dict())
                stale = 0
            else:
                stale += 1
                if stale >= patience:
                    break
        else:
            history.append({"epoch": epoch + 1, "loss": round(last_loss, 4)})

    # Возвращаем лучшую по валидации модель, а не последнюю. Если ни одна
    # эпоха не побила zero-shot претрейна, остаются его веса.
    if val_groups and best_metrics is not None:
        model.load_state_dict(best_state)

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
            all_t = torch.tensor([movie_feats[m.id][3] for m in chunk], dtype=torch.long, device=device)
            embs = model.encode_movie(all_v, all_n, all_e, all_t).cpu().numpy()
            for idx, m in enumerate(chunk):
                m.item_embedding = embs[idx].tolist()

    # Ранкер учится уже на готовых эмбеддингах и векторах пользователей.
    # Ошибка ранкера не должна ломать основное переобучение: без него
    # рекомендации продолжат работать на ручном блендинге.
    try:
        ranker_metrics = _train_ranker(
            model, movie_feats, real_samples, synth_samples, val_groups, device
        )
    except Exception as exc:  # pragma: no cover - защита от сбоя ранкера
        logger.exception("Не удалось обучить ранкер")
        ranker_metrics = {"trained": False, "reason": str(exc)}

    await db.commit()
    return {
        "trained": True,
        "epochs": len(history) or epochs,
        "best_epoch": best_epoch or None,
        "final_loss": round(last_loss, 4),
        "val_auc": best_metrics["auc"] if best_metrics else None,
        "val_ndcg10": best_metrics["ndcg10"] if best_metrics else None,
        "val_samples": best_metrics["samples"] if best_metrics else 0,
        "movies_updated": len(movies),
        "real_ratings_used": len(all_ratings),
        "watchlist_used": sum(1 for r in all_ratings if r.status == "watchlist"),
        "train_samples": len(real_samples),
        "synthetic_samples": len(synth_samples),
        "initialized_from": initialized_from,
        "zero_shot_val_auc": zero_shot_metrics["auc"] if zero_shot_metrics else None,
        "zero_shot_val_ndcg10": (
            zero_shot_metrics["ndcg10"] if zero_shot_metrics else None
        ),
        "ranker": ranker_metrics,
        "device": get_device_label(),
        "history": history,
    }


async def _cli_main() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        res = await train_and_update_embeddings(db, epochs=18)
        print("Обучение завершено:", res)


if __name__ == "__main__":
    asyncio.run(_cli_main())
