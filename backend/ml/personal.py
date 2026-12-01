"""
Персональный ранкер пользователя.

Общая Two-Tower модель и общий ранкер учатся на всех пользователях сразу.
Этого мало: у каждого свои жанры, актёры и атмосфера. Здесь для каждого
пользователя обучается маленькая pairwise-модель на его собственных парах
«понравившийся фильм vs непонравившийся».

Почему пары, а не обычная классификация:
- у активного пользователя позитивов в разы больше негативов;
- пар получается много даже при 20–30 оценках;
- модель напрямую учится ранжировать, а не предсказывать абсолютную оценку.

Модель использует только персональные признаки (нейросеть, режиссёр,
оператор, актёры, жанры, критерии). Качество, популярность и год остаются
общему ранкеру — они не зависят от пользователя.

Чтобы 2–3 случайные оценки не перевернули выдачу, персональная модель
проходит leave-one-out проверку: если на собственных оценках пользователя
она не бьёт общий ранкер, она отключается.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MIN_POSITIVES = 3
MIN_NEGATIVES = 2
MAX_PERSONAL_WEIGHT = 0.8
CONFIDENCE_PRIOR_PAIRS = 12.0
MIN_LOO_AUC = 0.5
MIN_IMPROVEMENT = 0.02
MAX_STRENGTH_IMPROVEMENT = 0.10

# Индексы в общем векторе RANKER_FEATURES:
# neural_score, director_hit, cinematographer_hit, actor_hit,
# actor_negative, genre_pos, genre_neg, criteria_hit.
# Качество, популярность, год и длительность сюда не входят: их учитывает
# общий ранкер, а персональная модель учится только личным сигналам.
PERSONAL_FEATURE_INDICES = (0, 5, 6, 7, 8, 9, 10, 11)


@dataclass(frozen=True)
class _PairwiseFit:
    coef: np.ndarray
    mean: np.ndarray
    scale: np.ndarray
    n_pairs: int
    n_positives: int
    n_negatives: int

    def score(self, features: list[float], indices: tuple[int, ...]) -> float:
        x = np.asarray(features, dtype=np.float32)[list(indices)]
        x = (x - self.mean) / self.scale
        z = float(np.dot(self.coef, x))
        z = max(-30.0, min(30.0, z))
        return float(1.0 / (1.0 + np.exp(-z)))


@dataclass(frozen=True)
class PersonalRanker:
    """Линейный pairwise-ранкер в пространстве персональных признаков."""

    fit: _PairwiseFit
    feature_indices: tuple[int, ...]
    loo_auc: float | None
    baseline_auc: float | None
    weight: float
    enabled: bool

    def score(self, features: list[float]) -> float:
        """Вероятность «зайдёт» [0, 1] по признакам фильма."""
        return self.fit.score(features, self.feature_indices)

    @property
    def n_pairs(self) -> int:
        return self.fit.n_pairs

    @property
    def n_positives(self) -> int:
        return self.fit.n_positives

    @property
    def n_negatives(self) -> int:
        return self.fit.n_negatives

    @property
    def confidence(self) -> float:
        """Насколько можно доверять модели по объёму данных."""
        return _confidence(self.fit.n_pairs)


def _confidence(pair_count: int) -> float:
    return min(
        MAX_PERSONAL_WEIGHT,
        pair_count / (pair_count + CONFIDENCE_PRIOR_PAIRS),
    )


def _auc(labels: list[float], scores: list[float]) -> float | None:
    positives = [s for label, s in zip(labels, scores) if label >= 0.5]
    negatives = [s for label, s in zip(labels, scores) if label < 0.5]
    if not positives or not negatives:
        return None
    wins = sum(1 for p in positives for n in negatives if p > n)
    ties = sum(1 for p in positives for n in negatives if p == n)
    return (wins + 0.5 * ties) / (len(positives) * len(negatives))


def _fit_pairwise(
    features: list[list[float]],
    labels: list[float],
    feature_indices: tuple[int, ...],
    regularization: float,
) -> _PairwiseFit | None:
    positives = [f for f, label in zip(features, labels) if label >= 0.5]
    negatives = [f for f, label in zip(features, labels) if label < 0.5]
    if len(positives) < MIN_POSITIVES or len(negatives) < MIN_NEGATIVES:
        return None

    indices = list(feature_indices)
    diffs = np.asarray(
        [
            [pos[i] - neg[i] for i in indices]
            for pos in positives
            for neg in negatives
        ],
        dtype=np.float32,
    )
    if diffs.size == 0:
        return None

    # Симметричные пары: (понравился - не понравился) -> 1,
    # (не понравился - понравился) -> 0. Так у логистической модели
    # всегда есть два класса, даже если реальных меток было две.
    pair_count = len(diffs)
    train_x = np.vstack([diffs, -diffs])
    train_y = np.concatenate(
        [np.ones(pair_count, dtype=np.float32), np.zeros(pair_count, dtype=np.float32)]
    )

    # Импорт внутри функции: sklearn нужен только при первом персональном
    # обучении, а не на старте API.
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler().fit(train_x)
    scaled = scaler.transform(train_x)

    model = LogisticRegression(
        fit_intercept=False,
        C=regularization,
        solver="liblinear",
        max_iter=1000,
    )
    model.fit(scaled, train_y)
    coef = np.asarray(model.coef_[0], dtype=np.float32)

    # Если признаки позитивов и негативов не различаются, модель бесполезна.
    if float(np.abs(coef).sum()) < 1e-6:
        return None

    return _PairwiseFit(
        coef=coef,
        mean=np.asarray(scaler.mean_, dtype=np.float32),
        scale=np.asarray(scaler.scale_, dtype=np.float32),
        n_pairs=pair_count,
        n_positives=len(positives),
        n_negatives=len(negatives),
    )


def train_personal_ranker(
    features: list[list[float]],
    labels: list[float],
    *,
    baseline_scores: list[float] | None = None,
    feature_indices: tuple[int, ...] = PERSONAL_FEATURE_INDICES,
    regularization: float = 0.02,
    min_improvement: float = MIN_IMPROVEMENT,
) -> PersonalRanker | None:
    """
    Обучает персональный ранкер на парах позитив/негатив.

    features — те же 12 признаков, что у общего ранкера.
    labels — мягкие цели [0, 1]; порог 0.5 делит на понравилось/нет.
    baseline_scores — скоры общего ранкера на тех же фильмах. Если переданы,
    модель проходит leave-one-out проверку и может быть отключена.
    """
    fit = _fit_pairwise(features, labels, feature_indices, regularization)
    if fit is None:
        return None

    loo_auc: float | None = None
    baseline_auc: float | None = None
    weight = _confidence(fit.n_pairs)
    enabled = True

    if baseline_scores is not None and len(baseline_scores) == len(features):
        baseline_auc = _auc(labels, baseline_scores)
        loo_scores: list[float] = []
        for index in range(len(features)):
            fold = _fit_pairwise(
                features[:index] + features[index + 1 :],
                labels[:index] + labels[index + 1 :],
                feature_indices,
                regularization,
            )
            loo_scores.append(
                fold.score(features[index], feature_indices) if fold else 0.5
            )
        loo_auc = _auc(labels, loo_scores)

        if baseline_auc is None or loo_auc is None:
            enabled = False
            weight = 0.0
        else:
            improvement = loo_auc - baseline_auc
            enabled = loo_auc >= MIN_LOO_AUC and improvement >= min_improvement
            if enabled:
                strength = min(1.0, improvement / MAX_STRENGTH_IMPROVEMENT)
                weight = min(
                    MAX_PERSONAL_WEIGHT,
                    _confidence(fit.n_pairs) * max(0.25, strength),
                )
            else:
                weight = 0.0

    return PersonalRanker(
        fit=fit,
        feature_indices=feature_indices,
        loo_auc=loo_auc,
        baseline_auc=baseline_auc,
        weight=weight,
        enabled=enabled,
    )
