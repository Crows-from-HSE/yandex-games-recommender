"""Логи, которые платформа собирает сама (#18): показы, «интересно», сессии, возвраты, оценки, причины.

Главная показывает игры с перекосом в популярное (как в реальности: 7% игр дают половину запусков);
доля слотов random_share — случайный трафик по всему каталогу. Игрок открывает карточку, если она
привлекательна, и тогда платформа видит исход игры.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .world import Users, World, appeal, reason, utility

POPULARITY_POWER = 3.0  # насколько главная перекошена в популярное


@dataclass
class Logs:
    user: np.ndarray  # номер игрока для каждого показа
    item: np.ndarray
    random: np.ndarray  # 1 — случайный трафик
    clicked: np.ndarray  # «интересно» / запустил
    liked: np.ndarray  # для запущенных: долго играл и вернулся (−1 — не запускал)
    minutes: np.ndarray  # для запущенных
    quit30: np.ndarray  # для запущенных: вышел за 30 с
    stars: np.ndarray  # 1–5, 0 — не оценил
    reason: np.ndarray  # номер причины отказа из world.REASONS, −1 — нет
    utility: np.ndarray  # истинная полезность — только для проверки, модели её не видят

    def __len__(self) -> int:
        return len(self.user)


def play_outcomes(
    world: World, users: Users, u: np.ndarray, item: np.ndarray, rng, rate_base: float = 0.05, common: bool = False
) -> dict:
    """Что происходит, если игрок запустил игру: полезность, «понравилась» (вернулся через неделю) и то,
    что платформа видит сразу, — минуты в игре, выход за 30 секунд и (иногда) звёзды."""
    util = utility(world, users, u, item, common=common)
    n = len(u)
    rated = rng.random(n) < rate_base + 0.1 * np.abs(np.tanh(util))
    return {
        "utility": util,
        "liked": (util > 0).astype(int),
        "minutes": np.exp(2.0 + 0.7 * util + 0.5 * rng.standard_normal(n)),
        "quit30": util + 0.5 * rng.standard_normal(n) < -1.2,
        "stars": np.where(rated, np.clip(np.round(3 + 1.3 * util + 0.5 * rng.standard_normal(n)), 1, 5), 0).astype(int),
    }


def exposure_probs(world: World) -> np.ndarray:
    w = np.exp(POPULARITY_POWER * world.popularity)
    return w / w.sum()


def generate(
    world: World,
    users: Users,
    impressions: int = 60,
    random_share: float = 0.0,
    reason_share: float = 0.5,
    rate_base: float = 0.05,
    seed: int = 0,
) -> Logs:
    """impressions показов на игрока. reason_share — доля отказов, у которых спросили причину."""
    rng = np.random.default_rng(seed)
    m = len(users)
    u = np.repeat(np.arange(m), impressions)
    item = rng.choice(world.n_items, size=m * impressions, p=exposure_probs(world))
    is_random = rng.random(len(u)) < random_share
    item[is_random] = rng.integers(0, world.n_items, is_random.sum())

    clicked = appeal(world, users, u, item) > 0
    out = play_outcomes(world, users, u, item, rng, rate_base)
    played = clicked
    liked = np.where(played, out["liked"], -1)
    minutes = np.where(played, out["minutes"], 0.0)
    quit30 = played & out["quit30"]
    stars = np.where(played, out["stars"], 0)
    util = out["utility"]
    asked = played & (liked == 0) & (rng.random(len(u)) < reason_share)
    why = np.full(len(u), -1)
    if asked.any():
        why[asked] = reason(world, users, u[asked], item[asked])
    return Logs(u, item, is_random.astype(int), clicked.astype(int), liked, minutes, quit30.astype(int),
                stars.astype(int), why, util)  # fmt: skip
