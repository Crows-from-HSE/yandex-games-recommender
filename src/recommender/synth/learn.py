"""Модель платформы, обученная только на логах (#18). Истинных вкусов, качества и полезности она не видит.

    logit P(понравится) = ⟨θ_игрока, e_игры⟩ + β_игры + b_игрока + c · телеметрия

e и β стартуют с публичных векторов и рейтинга (они у платформы есть) и дообучаются на логах; c — веса
рекламы, технических проблем и «неудобно на телефоне» (если телеметрия есть в сценарии). Что считается
меткой и какие отказы учат вкус, задаёт сценарий данных.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

from .logs import Logs
from .world import REASONS, Users, World

TASTE_REASON = REASONS.index("не мой жанр")


@dataclass(frozen=True)
class Scenario:
    name: str
    outcome: bool = False  # метка — исход игры (долго играл и вернулся); иначе — «интересно»
    telemetry: bool = False  # реклама, техника, удобство на телефоне и устройство игрока известны
    reasons: bool = False  # отказы не из-за вкуса не учат вкус
    random_share: float = 0.0  # доля случайного трафика в логах


@dataclass
class PlatformModel:
    scenario: Scenario
    item_vec: np.ndarray  # n × D
    item_bias: np.ndarray  # n
    telemetry_w: np.ndarray  # 3: реклама, техника, неудобно на телефоне
    taste_mean: np.ndarray  # D: средний вкус обучающих игроков
    taste_cov: np.ndarray  # D × D
    bias_sd: float  # разброс строгости игроков
    genre_mean: dict[str, np.ndarray] = field(default_factory=dict)  # средний вкус выбравших жанр
    prior_scale: float = 1.0  # множитель априорной неуверенности о новом игроке

    def telemetry(self, world: World, mobile: float, items: np.ndarray | slice = slice(None)) -> np.ndarray:
        if not self.scenario.telemetry:
            return np.zeros_like(self.item_bias[items])
        x = np.column_stack([world.ads[items], world.tech[items], mobile * (1 - world.mobile_ok[items])])
        return x @ self.telemetry_w

    def prior(self, genres: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Априорный вкус по жанрам онбординга; без жанров — средний."""
        means = [self.genre_mean[g] for g in genres if g in self.genre_mean]
        mean = np.mean(means, axis=0) if means else self.taste_mean
        return mean.copy(), self.taste_cov * self.prior_scale


def _samples(logs: Logs, users: Users, world: World, sc: Scenario):
    """Пары для обучения: (игрок, игра, метка, вес, учит ли вкус, устройство)."""
    if sc.outcome:
        played = logs.liked >= 0
        # пролистанная карточка — слабый сигнал «не моё»: человек не стал даже пробовать
        y = np.where(played, logs.liked, 0).astype(float)
        weight = np.where(played, 1.0, 0.3)
        taste = np.ones(len(logs), bool)
        if sc.reasons:
            taste &= ~((logs.liked == 0) & (logs.reason >= 0) & (logs.reason != TASTE_REASON))
    else:
        y = logs.clicked.astype(float)
        weight = np.ones(len(logs))
        taste = np.ones(len(logs), bool)
    return logs.user, logs.item, y, weight, taste, users.mobile[logs.user]


def train(
    world: World, users: Users, logs: Logs, sc: Scenario, epochs: int = 80, lr: float = 0.05, reg: float = 1.0
) -> tuple[PlatformModel, np.ndarray]:
    """Логистическая факторизация Adam-ом по всем логам. Возвращает модель и вкусы обучающих игроков.

    Потери — сумма по показам, reg — L2 как гауссово априорное N(0, 1/reg) на каждый параметр: без него
    у игроков с парой десятков показов векторы раздуваются, и адаптивная сессия по ним шумит.
    """
    u, i, y, w, taste_mask, mobile = _samples(logs, users, world, sc)
    m, n, dim = len(users), world.n_items, world.public_taste.shape[1]
    theta = users.public_taste.copy()  # платформа знает историю игрока
    e = world.public_taste.copy()
    beta = 0.5 * world.public_quality.copy()
    b = np.zeros(m)
    c = np.zeros(3)
    x_tel = np.column_stack([world.ads[i], world.tech[i], mobile * (1 - world.mobile_ok[i])]) if sc.telemetry else None
    by_user = sp.csr_matrix((np.ones(len(u)), (u, np.arange(len(u)))), shape=(m, len(u)))
    by_item = sp.csr_matrix((np.ones(len(i)), (i, np.arange(len(i)))), shape=(n, len(i)))
    params = [theta, e, beta, b, c]
    mom = [np.zeros_like(p) for p in params]
    vel = [np.zeros_like(p) for p in params]
    for step in range(1, epochs + 1):
        dot = (theta[u] * e[i]).sum(1) * taste_mask
        logit = dot + beta[i] + b[u] + (x_tel @ c if x_tel is not None else 0)
        g = w * (1 / (1 + np.exp(-logit)) - y)  # dLoss/dlogit
        gt = g * taste_mask
        grads = [
            by_user @ (gt[:, None] * e[i]) + reg * theta,
            by_item @ (gt[:, None] * theta[u]) + reg * e,
            by_item @ g + reg * beta,
            by_user @ g + reg * b,
            x_tel.T @ g if x_tel is not None else np.zeros(3),
        ]
        for k, (p, gr) in enumerate(zip(params, grads, strict=True)):  # Adam
            mom[k] = 0.9 * mom[k] + 0.1 * gr
            vel[k] = 0.999 * vel[k] + 0.001 * gr**2
            p -= lr * (mom[k] / (1 - 0.9**step)) / (np.sqrt(vel[k] / (1 - 0.999**step)) + 1e-8)
    genre_mean: dict[str, list[int]] = {}
    for k, gs in enumerate(users.genres):
        for gname in gs:
            genre_mean.setdefault(gname, []).append(k)
    model = PlatformModel(
        scenario=sc,
        item_vec=e,
        item_bias=beta,
        telemetry_w=c,
        taste_mean=theta.mean(0),
        # форма неуверенности о новом игроке — разброс вкусов обучающих игроков; её масштаб prior_scale
        # подбирается на валидационных игроках (experiment.tune_prior): слишком узко — сессия не учится,
        # слишком широко — разносит после первых ответов
        taste_cov=np.cov(theta.T) + 1e-4 * np.eye(dim),
        bias_sd=float(b.std()),
        genre_mean={gname: theta[idx].mean(0) for gname, idx in genre_mean.items() if len(idx) >= 20},
    )
    return model, theta
