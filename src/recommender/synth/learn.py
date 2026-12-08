"""Модель платформы, обученная только на логах (#18, #20). Истинных вкусов, качества и полезности она не видит.

    logit P(понравится) = ⟨φ_игрока, x_игры⟩ + β_игры + c · g_игры

    x_игры = [e (вектор вкуса), 1, реклама, сложность, сложность²]   — личная часть, веса у каждого игрока свои:
    φ_игрока = [θ (вкус), b (строгость), a (чувствительность к рекламе), s₁, s₂ (навык против сложности)]
    g_игры = [реклама, техника, неудобно на телефоне] — общая часть, веса c общие

Сложность — только в личной части: её эффект зависит от навыка (хорошо, когда сложность ему по силам),
а средний по всем эффект уже несёт качество игры β. Общий признак «сложность» вредил: модель учила
«чем легче, тем лучше для всех» (проверено: 0,766 против 0,830).

e и β стартуют с публичных векторов и рейтинга (они у платформы есть) и дообучаются на логах. Что известно
и что считается меткой, задаёт сценарий данных. Причина отказа обновляет только свою часть профиля:
«не мой жанр» — вкус, «реклама» — чувствительность к рекламе, «сложно или скучно» — навык.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from sklearn.linear_model import LogisticRegression

from .logs import Logs
from .world import REASONS, Users, World

TASTE_REASON = REASONS.index("не мой жанр")
ADS_REASON = REASONS.index("реклама")
DIFFICULTY_REASON = REASONS.index("слишком сложно или скучно")
EXTRA = 4  # личные параметры сверх вкуса: строгость, реклама, навык ×2
BLOCKS = ("taste", "bias", "ads", "skill")


@dataclass(frozen=True)
class Scenario:
    name: str
    outcome: bool = False  # метка — исход игры; иначе — «интересно»
    telemetry: bool = False  # реклама, техника, удобство на телефоне и устройство игрока известны
    reasons: bool = False  # причина отказа обновляет только свою часть профиля
    random_share: float = 0.0  # доля случайного трафика в логах
    immediate: bool = False  # в сессии — только то, что видно сразу (минуты, выход за 30 с), а не возврат через неделю
    stars: bool = False  # звёзды, если игрок их поставил, — точная метка
    personal_ads: bool = False  # личная чувствительность к рекламе в профиле
    skill: bool = False  # сложность игры известна (телеметрия уровней), в профиле — личный навык


def block_mask(sc: Scenario, liked: np.ndarray, why: np.ndarray) -> np.ndarray:
    """Какие части профиля учит каждый ответ: k × 4 (вкус, строгость, реклама, навык)."""
    mask = np.ones((len(liked), 4), bool)
    if not sc.reasons:
        return mask
    known = (liked == 0) & (why >= 0) & (why != TASTE_REASON)
    mask[known, 0] = False  # отказ не из-за вкуса не двигает вкус
    mask[known & (why != ADS_REASON), 2] = False
    mask[known & (why != DIFFICULTY_REASON), 3] = False
    return mask


@dataclass
class PlatformModel:
    scenario: Scenario
    item_vec: np.ndarray  # n × D
    item_bias: np.ndarray  # n
    global_w: np.ndarray  # 3: реклама, техника, неудобно на телефоне
    personal_mean: np.ndarray  # D + 4: средний профиль обучающих игроков
    personal_cov: np.ndarray  # (D + 4)²
    genre_mean: dict[str, np.ndarray] = field(default_factory=dict)  # средний вкус выбравших жанр
    play_w: np.ndarray = field(default_factory=lambda: np.zeros(8))  # P(понравится | минуты, выход за 30 с, звёзды)
    prior_scale: float = 1.0  # множитель априорной неуверенности о новом игроке
    _x: np.ndarray | None = field(default=None, repr=False)  # кеш personal_features для сессий

    def personal_features(self, world: World) -> np.ndarray:
        """n × (D + 4): x_игры для личной части."""
        sc = self.scenario
        ads = world.ads if (sc.personal_ads and sc.telemetry) else np.zeros(world.n_items)
        d = world.difficulty if (sc.skill and sc.telemetry) else np.zeros(world.n_items)
        extra = np.column_stack([np.ones(world.n_items), ads, d, d**2])
        return np.hstack([self.item_vec, extra])

    def base(self, world: World, mobile: float) -> np.ndarray:
        """β + c · g для всех игр при данном устройстве игрока."""
        return self.item_bias + global_features(world, self.scenario, mobile) @ self.global_w

    def prior(self, genres: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Априорный профиль: вкус — средний у выбравших те же жанры, остальное — среднее по игрокам."""
        mean = self.personal_mean.copy()
        means = [self.genre_mean[g] for g in genres if g in self.genre_mean]
        if means:
            mean[:-EXTRA] = np.mean(means, axis=0)
        return mean, self.personal_cov * self.prior_scale

    def like_from_play(self, minutes: float, quit30: bool, stars: int = 0) -> float:
        """Вероятность «понравилась» по тому, что видно сразу после игры; stars = 0 — не оценил."""
        z = self.play_w @ _play_features(np.array([minutes]), np.array([quit30]), np.array([stars]))[0]
        return float(1 / (1 + np.exp(-z)))


def global_features(world: World, sc: Scenario, mobile, items=slice(None)) -> np.ndarray:
    n = len(world.ads[items])
    if not sc.telemetry:
        return np.zeros((n, 3))
    return np.column_stack([world.ads[items], world.tech[items], mobile * (1 - world.mobile_ok[items])])


def _samples(logs: Logs, sc: Scenario):
    """Метка, вес и маска частей профиля для каждого показа."""
    if not sc.outcome:
        return logs.clicked.astype(float), np.ones(len(logs)), np.ones((len(logs), 4), bool)
    played = logs.liked >= 0
    # пролистанная карточка — слабый сигнал «не моё»: человек не стал даже пробовать. Решение он принял по
    # обложке, жанру и рейтингу, не видя ни рекламы, ни сложности, ни багов, — поэтому пролистывание не учит
    # личные чувствительность к рекламе и навык. Качество игр учится и на пролистываниях: только на сыгранных
    # оценка смещена — туда попадают игры, которые уже понравились по карточке (проверено: 0,65 против 0,81)
    y = np.where(played, logs.liked, 0).astype(float)
    weight = np.where(played, 1.0, 0.3)
    mask = block_mask(sc, logs.liked, logs.reason)
    mask[~played, 2:] = False  # строгость учится и на пролистываниях: она поглощает общую долю отказов
    return y, weight, mask


def _play_features(minutes: np.ndarray, quit30: np.ndarray, stars: np.ndarray) -> np.ndarray:
    """[1, log(1 + минуты), вышел за 30 с, звёзды 1–5 one-hot] — 0 звёзд значит «не оценил»."""
    onehot = (np.asarray(stars)[:, None] == np.arange(1, 6)).astype(float)
    return np.column_stack([np.ones(len(minutes)), np.log1p(minutes), np.asarray(quit30, float), onehot])


def _play_model(logs: Logs, use_stars: bool, seed: int = 0) -> np.ndarray:
    """P(вернулся через неделю | что видно сразу) по историческим логам — честный сигнал в сессии.

    Звёзды калибруются так же, а не порогом «≥ 4»: порог смещён относительно «понравилось»."""
    played = np.flatnonzero(logs.liked >= 0)
    if len(played) < 10 or len(np.unique(logs.liked[played])) < 2:
        return np.zeros(8)
    rng = np.random.default_rng(seed)
    idx = rng.choice(played, size=min(len(played), 300000), replace=False)
    stars = logs.stars[idx] if use_stars else np.zeros(len(idx), int)
    x = _play_features(logs.minutes[idx], logs.quit30[idx], stars)[:, 1:]
    clf = LogisticRegression(max_iter=1000).fit(x, logs.liked[idx])
    return np.array([clf.intercept_[0], *clf.coef_[0]])


def train(
    world: World, users: Users, logs: Logs, sc: Scenario, epochs: int = 80, lr: float = 0.05, reg: float = 1.0
) -> tuple[PlatformModel, np.ndarray]:
    """Логистическая факторизация Adam-ом по всем логам. Возвращает модель и профили обучающих игроков.

    Потери — сумма по показам, reg — L2 как гауссово априорное N(0, 1/reg) на каждый параметр: без него
    у игроков с парой десятков показов векторы раздуваются, и адаптивная сессия по ним шумит.
    """
    u, i = logs.user, logs.item
    y, w, mask = _samples(logs, sc)
    m, n, dim = len(users), world.n_items, world.public_taste.shape[1]
    model = PlatformModel(
        sc, world.public_taste.copy(), 0.5 * world.public_quality.copy(), np.zeros(3),
        np.zeros(dim + EXTRA), np.eye(dim + EXTRA),
    )  # fmt: skip
    e, beta, c = model.item_vec, model.item_bias, model.global_w
    phi = np.zeros((m, dim + EXTRA))
    phi[:, :dim] = users.public_taste  # платформа знает историю игрока
    extra_x = model.personal_features(world)[:, dim:]  # n × 4: 1, реклама, сложность, сложность²
    g = global_features(world, sc, users.mobile[u], i)
    cols = np.repeat(mask[:, 1:], [1, 1, 2], axis=1)  # маска по колонкам extra: строгость, реклама, навык ×2
    by_user = sp.csr_matrix((np.ones(len(u)), (u, np.arange(len(u)))), shape=(m, len(u)))
    by_item = sp.csr_matrix((np.ones(len(i)), (i, np.arange(len(i)))), shape=(n, len(i)))
    params = [phi, e, beta, c]
    mom = [np.zeros_like(p) for p in params]
    vel = [np.zeros_like(p) for p in params]
    taste = mask[:, 0]
    for step in range(1, epochs + 1):
        theta = phi[:, :dim]
        xe = extra_x[i] * cols
        logit = (theta[u] * e[i]).sum(1) * taste + (phi[u, dim:] * xe).sum(1) + beta[i] + g @ c
        grad = w * (1 / (1 + np.exp(-logit)) - y)  # dLoss/dlogit
        gt = grad * taste
        d_phi = np.hstack([by_user @ (gt[:, None] * e[i]), by_user @ (grad[:, None] * xe)]) + reg * phi
        grads = [d_phi, by_item @ (gt[:, None] * theta[u]) + reg * e, by_item @ grad + reg * beta, g.T @ grad]
        for k, (p, gr) in enumerate(zip(params, grads, strict=True)):  # Adam
            mom[k] = 0.9 * mom[k] + 0.1 * gr
            vel[k] = 0.999 * vel[k] + 0.001 * gr**2
            p -= lr * (mom[k] / (1 - 0.9**step)) / (np.sqrt(vel[k] / (1 - 0.999**step)) + 1e-8)

    genre_users: dict[str, list[int]] = {}
    for k, gs in enumerate(users.genres):
        for gname in gs:
            genre_users.setdefault(gname, []).append(k)
    model.genre_mean = {gn: phi[idx, :dim].mean(0) for gn, idx in genre_users.items() if len(idx) >= 20}
    model.personal_mean = phi.mean(0)
    # форма неуверенности о новом игроке — разброс профилей обучающих игроков; масштаб prior_scale
    # подбирается на валидационных игроках (experiment.tune_prior)
    model.personal_cov = np.cov(phi.T) + 1e-4 * np.eye(dim + EXTRA)
    if sc.outcome:
        model.play_w = _play_model(logs, sc.stars)
    return model, phi
