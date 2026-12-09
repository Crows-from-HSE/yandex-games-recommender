"""Калибровка мира (#18): на «бедных» данных он должен воспроизводить наши реальные цифры.

Цели — из docs/dataset.md: среди запущенных и оценённых игр доля 4–5★ около 74%; внутри игрока качество
игры (байесовское среднее) отличает понравившиеся от непонравившихся с AUC ≈ 0,70, а сходство по
публичным векторам вкуса — только ≈ 0,54.
"""

from __future__ import annotations

import numpy as np

from .logs import Logs

TARGETS = {"доля 4–5★ среди оценённых": 0.74, "AUC качества": 0.70, "AUC вкуса по публичным векторам": 0.54}


def within_user_auc(user: np.ndarray, score: np.ndarray, label: np.ndarray) -> float:
    """Средний по игрокам AUC: доля пар (понравилась, нет) у одного игрока, где первая выше."""
    order = np.argsort(user, kind="stable")
    user, score, label = user[order], score[order], label[order]
    bounds = np.flatnonzero(np.diff(user)) + 1
    aucs = []
    for s, y in zip(np.split(score, bounds), np.split(label, bounds), strict=True):
        pos, neg = s[y == 1], s[y == 0]
        if len(pos) and len(neg):
            aucs.append(((pos[:, None] > neg[None]) + 0.5 * (pos[:, None] == neg[None])).mean())
    return float(np.mean(aucs)) if aucs else float("nan")


def hit_rates(world, users, samples: int = 200000) -> dict[str, float]:
    """Допущение (#18): хит (топ-10% по качеству) нравится тем, кому он по вкусу, и редко — остальным.

    Публичные данные об этом молчат: человек сам выбирает игры по вкусу. Измерить это может только
    случайный трафик платформы — поэтому это допущение, а не калибровка.
    """
    from .world import utility

    rng = np.random.default_rng(2)
    u = rng.integers(0, len(users), samples)
    i = rng.integers(0, world.n_items, samples)
    taste = (users.taste[u] * world.taste[i]).sum(1)
    liked = utility(world, users, u, i) > 0
    hit = world.quality[i] >= np.quantile(world.quality, 0.9)
    lo, hi = np.quantile(taste, [0.25, 0.75])
    return {
        "хит по вкусу": float(liked[hit & (taste >= hi)].mean()),
        "хит не по вкусу": float(liked[hit & (taste <= lo)].mean()),
    }


def stats(world, users, logs: Logs) -> dict[str, float]:
    played = logs.liked >= 0
    u, i, y = logs.user[played], logs.item[played], logs.liked[played]
    taste = (users.public_taste[u] * world.public_taste[i]).sum(1)
    rated = logs.stars > 0
    return {
        "доля 4–5★ среди оценённых": float((logs.stars[rated] >= 4).mean()),
        "доля понравившихся среди запущенных": float(y.mean()),
        "AUC качества": within_user_auc(u, world.public_quality[i], y),
        "AUC вкуса по публичным векторам": within_user_auc(u, taste, y),
        "доля «интересно» на главной": float(logs.clicked.mean()),
    }
