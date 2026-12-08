"""Адаптивная выдача (#18, #20): байесовский профиль нового игрока, обновляется после каждого ответа.

Профиль φ = [вкус θ, строгость b, чувствительность к рекламе a, навык s₁, s₂] неизвестен; априорно —
N(средний профиль, Σ), вкус — по жанрам онбординга. После каждой карточки — онлайн-шаг логистической
регрессии (приближение Лапласа, формула Шермана — Моррисона), причём ответ учит только свою часть профиля.
Следующая карточка — по вероятности «понравится»: жадно по среднему или по сэмплу (Томпсон).
Один шаг — умножение матрицы игр на вектор профиля: доли миллисекунды на 20 тыс. игр.
"""

from __future__ import annotations

import numpy as np

from .learn import EXTRA, PlatformModel, Scenario, block_mask
from .world import World


class Session:
    def __init__(self, model: PlatformModel, world: World, genres: list[str], mobile: float, rng: np.random.Generator):
        self.model, self.rng = model, rng
        self.mean, self.cov = model.prior(genres)
        self.x = model.personal_features(world) if model._x is None else model._x
        model._x = self.x  # одна матрица на все сессии модели
        self.base = model.base(world, mobile)
        self.dim = len(self.mean) - EXTRA
        self.shown: list[int] = []

    def probabilities(self, sample: bool = False) -> np.ndarray:
        params = self.rng.multivariate_normal(self.mean, self.cov) if sample else self.mean
        p = 1 / (1 + np.exp(-(self.x @ params + self.base)))
        p[self.shown] = -1
        return p

    def next(self, policy: str = "greedy") -> tuple[int, float]:
        """Следующая игра и оценка вероятности «понравится» по среднему профилю."""
        p_mean = self.probabilities()
        item = int(np.argmax(self.probabilities(sample=True) if policy == "thompson" else p_mean))
        self.shown.append(item)
        return item, float(p_mean[item])

    def update(self, item: int, label: float, weight: float = 1.0, mask: np.ndarray | None = None) -> None:
        """Онлайн-шаг логистической регрессии; mask — какие части профиля учит ответ (вкус, строгость,
        реклама, навык). label может быть мягким — вероятностью «понравилась»."""
        x = self.x[item].copy()
        if mask is not None:
            x[: self.dim] *= mask[0]
            x[self.dim :] *= np.repeat(mask[1:], [1, 1, 2])
        p = 1 / (1 + np.exp(-(self.x[item] @ self.mean + self.base[item])))
        c = weight * p * (1 - p)
        sx = self.cov @ x
        self.cov -= np.outer(sx, sx) * c / (1 + c * x @ sx)
        self.mean += self.cov @ x * weight * (label - p)


def feedback(
    sc: Scenario, model: PlatformModel, interested: bool, outcome: dict | None, why: int
) -> tuple[float, float, np.ndarray]:
    """Что платформа узнаёт о карточке в сценарии: (метка, вес, маска частей профиля).

    outcome — исход игры, если её запустили: liked (возврат через неделю), minutes, quit30, stars.
    """
    full = np.ones(4, bool)
    if not sc.outcome:
        return float(interested), 1.0, full
    if not interested or outcome is None:
        # карточку пролистали по обложке и жанру: это говорит о вкусе, но не о рекламе и навыке
        return 0.0, 0.3, np.array([True, True, False, False])
    if sc.immediate:
        stars = outcome["stars"] if sc.stars else 0
        label = model.like_from_play(outcome["minutes"], outcome["quit30"], stars)
    else:
        label = float(outcome["liked"])
    liked = np.array([int(label >= 0.5)])
    return label, 1.0, block_mask(sc, liked, np.array([why]))[0]
