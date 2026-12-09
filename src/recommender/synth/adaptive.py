"""Адаптивная выдача (#18): байесовский профиль нового игрока, обновляется после каждого ответа.

Вкус игрока θ и его строгость b — неизвестны; априорно θ ~ N(средний вкус выбравших те же жанры, Σ),
b ~ N(0, σ_b²). После каждой карточки — онлайн-обновление логистической регрессии (приближение Лапласа,
формула Шермана — Моррисона). Следующая карточка — по вероятности «понравится»: жадно по среднему
или по сэмплу из апостериорного распределения (Томпсон) — тогда выдача сама исследует вкус.
"""

from __future__ import annotations

import numpy as np

from .learn import TASTE_REASON, PlatformModel
from .world import World


class Session:
    def __init__(self, model: PlatformModel, world: World, genres: list[str], mobile: float, rng: np.random.Generator):
        self.model, self.world, self.rng = model, world, rng
        mean, cov = model.prior(genres)
        dim = len(mean)
        # вектор параметров: [θ, b]
        self.mean = np.append(mean, 0.0)
        self.cov = np.zeros((dim + 1, dim + 1))
        self.cov[:dim, :dim] = cov
        self.cov[dim, dim] = max(model.bias_sd, 0.1) ** 2 * model.prior_scale
        self.base = model.item_bias + model.telemetry(world, mobile)
        self.shown: list[int] = []

    def _features(self, items) -> np.ndarray:
        e = self.model.item_vec[items]
        return np.hstack([e, np.ones((len(e), 1))]) if e.ndim == 2 else np.append(e, 1.0)

    def probabilities(self, sample: bool = False) -> np.ndarray:
        params = self.rng.multivariate_normal(self.mean, self.cov) if sample else self.mean
        logit = self.model.item_vec @ params[:-1] + params[-1] + self.base
        p = 1 / (1 + np.exp(-logit))
        p[self.shown] = -1
        return p

    def next(self, policy: str = "thompson") -> tuple[int, float]:
        """Следующая игра и оценка вероятности «понравится» по среднему профилю."""
        p_mean = self.probabilities()
        item = int(np.argmax(self.probabilities(sample=True) if policy == "thompson" else p_mean))
        self.shown.append(item)
        return item, float(p_mean[item])

    def update(self, item: int, label: float, weight: float = 1.0, taste: bool = True) -> None:
        """Онлайн-шаг логистической регрессии. taste=False — отказ не из-за вкуса: учим только строгость."""
        x = self._features(item)
        if not taste:
            x = x.copy()
            x[:-1] = 0
        p = 1 / (1 + np.exp(-(x @ self.mean + self.base[item])))
        c = weight * p * (1 - p)
        sx = self.cov @ x
        self.cov -= np.outer(sx, sx) * c / (1 + c * x @ sx)
        self.mean += self.cov @ x * weight * (label - p)


def feedback(sc_outcome: bool, sc_reasons: bool, interested: bool, liked: bool, why: int) -> tuple[float, float, bool]:
    """Что платформа узнаёт о карточке в сценарии: (метка, вес, учит ли вкус)."""
    if not sc_outcome:
        return float(interested), 1.0, True
    if not interested:
        return 0.0, 0.3, True
    taste = not (sc_reasons and not liked and why >= 0 and why != TASTE_REASON)
    return float(liked), 1.0, taste
