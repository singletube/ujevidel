"""
Собственная рекомендательная нейросеть на PyTorch: Two-Tower Network ("Две башни").

Идея архитектуры (как в рекомендациях YouTube / Netflix):
1. Башня Фильма (MovieTower):
   Принимает признаки фильма:
   - вектор вайба/сюжета (384d)
   - числовые характеристики (год выпуска, длительность, рейтинги КП и IMDb, 24 оценки критериев)
   - хэш-эмбеддинги жанров, режиссеров, операторов и актеров (Feature Hashing -> EmbeddingBag)
   И сжимает всё это в единый L2-нормированный вектор фильма размером 64 числа (item_embedding).

2. Башня Пользователя (UserTower):
   Принимает историю оценённых фильмов пользователя (их item_embedding),
   его оценки (от -1 для дизлайка/1 балла до +1 для 10 баллов)
   и матрицу критериев (что именно пользователь отметил как сильные/слабые стороны:
   сеттинг, актёрка, режиссура, операторка, сценарий, саундтрек, темп).
   Через механизм внимания (Criteria-Aware Attention) строит 64-мерный вектор вкуса пользователя.

3. Предсказание:
   Косинусное сходство (скалярное произведение L2-нормированных векторов) между
   вектором пользователя и вектором фильма предсказывает, насколько фильм зайдет (0..1).
"""

import hashlib
import torch
import torch.nn as nn
import torch.nn.functional as F

ITEM_EMB_DIM = 64
VIBE_DIM = 384
ENTITY_BUCKETS = 2048  # Размер хэш-таблицы для режиссеров, операторов, актеров и жанров

CRITERIA_ORDER = [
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
NUM_CRITERIA = len(CRITERIA_ORDER)
NUM_NUMERIC_FEATS = 4 + NUM_CRITERIA


def hash_entity(prefix: str, name: str) -> int:
    """Детерминированно переводит имя персоны или жанра в индекс 1..ENTITY_BUCKETS-1 (0 зарезервирован под padding)."""
    key = f"{prefix}:{name.strip().lower()}".encode("utf-8")
    digest = hashlib.blake2b(key, digest_size=8).digest()
    return 1 + (int.from_bytes(digest, "little") % (ENTITY_BUCKETS - 1))


class MovieTower(nn.Module):
    def __init__(self, emb_dim: int = ITEM_EMB_DIM) -> None:
        super().__init__()
        self.entity_emb = nn.Embedding(ENTITY_BUCKETS, 32, padding_idx=0)
        # Вход: 384 (vibe) + NUM_NUMERIC_FEATS (год, длительность, imdb, kp + 24 критерия) + 32 (средний эмбеддинг персон/жанров)
        in_dim = VIBE_DIM + NUM_NUMERIC_FEATS + 32
        self.net = nn.Sequential(
            nn.Linear(in_dim, 192),
            nn.LayerNorm(192),
            nn.GELU(),
            nn.Dropout(0.15),
            nn.Linear(192, 128),
            nn.GELU(),
            nn.Linear(128, emb_dim),
        )

    def forward(
        self,
        vibe_vec: torch.Tensor,       # [B, 384]
        numeric_feats: torch.Tensor,  # [B, 11]
        entity_ids: torch.Tensor,     # [B, max_entities]
    ) -> torch.Tensor:
        # Маска ненулевых сущностей для усреднения
        mask = (entity_ids != 0).unsqueeze(-1).float()  # [B, max_entities, 1]
        ent_vecs = self.entity_emb(entity_ids) * mask   # [B, max_entities, 32]
        denom = mask.sum(dim=1).clamp(min=1.0)
        pooled_ent = ent_vecs.sum(dim=1) / denom        # [B, 32]

        x = torch.cat([vibe_vec, numeric_feats, pooled_ent], dim=-1)
        out = self.net(x)
        return F.normalize(out, p=2, dim=-1)


class UserTower(nn.Module):
    def __init__(self, emb_dim: int = ITEM_EMB_DIM) -> None:
        super().__init__()
        # Преобразует (item_emb [64] + score_signal [1] + criteria_flags [24]) в скрытое представление
        self.history_proj = nn.Sequential(
            nn.Linear(emb_dim + 1 + NUM_CRITERIA, 128),
            nn.GELU(),
            nn.Linear(128, emb_dim),
        )
        # Слой внимания для взвешивания значимости каждого фильма в истории пользователя
        self.attn = nn.Sequential(
            nn.Linear(emb_dim + 1 + NUM_CRITERIA, 32),
            nn.Tanh(),
            nn.Linear(32, 1),
        )
        self.out_proj = nn.Sequential(
            nn.Linear(emb_dim, emb_dim),
            nn.GELU(),
            nn.Linear(emb_dim, emb_dim),
        )

    def forward(
        self,
        hist_item_embs: torch.Tensor,  # [B, H, 64]
        hist_scores: torch.Tensor,     # [B, H, 1]  в диапазоне [-1, 1]
        hist_criteria: torch.Tensor,   # [B, H, 24] +1 лайкнул критерий, -1 дизлайкнул, 0 нейтрально
        hist_mask: torch.Tensor,       # [B, H]     1.0 если реальная запись, 0.0 если padding
    ) -> torch.Tensor:
        x = torch.cat([hist_item_embs, hist_scores, hist_criteria], dim=-1)
        projected = self.history_proj(x)  # [B, H, 64]

        attn_logits = self.attn(x).squeeze(-1)  # [B, H]
        attn_logits = attn_logits.masked_fill(hist_mask == 0, -1e9)
        weights = F.softmax(attn_logits, dim=-1).unsqueeze(-1)  # [B, H, 1]

        # Взвешенная сумма с учетом знака оценки (чтобы дизлайки отталкивали вектор)
        signed_proj = projected * (0.5 + hist_scores)
        pooled = (signed_proj * weights).sum(dim=1)  # [B, 64]

        user_vec = self.out_proj(pooled)
        return F.normalize(user_vec, p=2, dim=-1)


class MovieTwoTowerNet(nn.Module):
    """Полная модель «Две башни» для обучения и инференса."""

    def __init__(self, emb_dim: int = ITEM_EMB_DIM) -> None:
        super().__init__()
        self.movie_tower = MovieTower(emb_dim=emb_dim)
        self.user_tower = UserTower(emb_dim=emb_dim)
        # Обучаемый температурный коэффициент для калибровки логитов
        self.logit_scale = nn.Parameter(torch.tensor(4.0))

    def encode_movie(
        self,
        vibe_vec: torch.Tensor,
        numeric_feats: torch.Tensor,
        entity_ids: torch.Tensor,
    ) -> torch.Tensor:
        return self.movie_tower(vibe_vec, numeric_feats, entity_ids)

    def encode_user(
        self,
        hist_item_embs: torch.Tensor,
        hist_scores: torch.Tensor,
        hist_criteria: torch.Tensor,
        hist_mask: torch.Tensor,
    ) -> torch.Tensor:
        return self.user_tower(hist_item_embs, hist_scores, hist_criteria, hist_mask)

    def forward(
        self,
        target_vibe: torch.Tensor,
        target_num: torch.Tensor,
        target_ent: torch.Tensor,
        hist_item_embs: torch.Tensor,
        hist_scores: torch.Tensor,
        hist_criteria: torch.Tensor,
        hist_mask: torch.Tensor,
    ) -> torch.Tensor:
        item_vec = self.encode_movie(target_vibe, target_num, target_ent)
        user_vec = self.encode_user(hist_item_embs, hist_scores, hist_criteria, hist_mask)
        # Косинусное сходство в [-1, 1] -> приводим к вероятности [0, 1]
        cos_sim = (item_vec * user_vec).sum(dim=-1)
        return torch.sigmoid(self.logit_scale * cos_sim)
