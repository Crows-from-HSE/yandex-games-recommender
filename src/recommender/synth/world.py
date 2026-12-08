"""Синтетический мир (#18): настоящий каталог и вкусы реальных игроков плюс то, чего нет в публичных данных.

Из реальных данных: вкусовые векторы игр (наш гибрид, сжатый PCA), качество (байесовское среднее оценок),
популярность, жанры; вкус игрока — среднее векторов игр из истории реального игрока.

Допущения (подписываются на графиках): у игр есть скрытые свойства — часть вкуса, не видная по публичным
векторам, плотность рекламы, технические проблемы, удобство на телефоне, сложность; у игроков — устройство,
чувствительность к рекламе, навык, строгость. Чему равны веса, решает калибровка (calibrate.py): на
«бедных» данных мир должен воспроизводить наши реальные цифры.

«Понравилась» = полезность игры для игрока U > 0: человек долго играл и вернулся. Карточку он оценивает
по тому, что видно (обложка, название, жанры, рейтинг), — это «привлекательность» A, по ней решает
«интересно» и запускает игру; понравится ли, решает U.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from sklearn.decomposition import PCA

TASTE_DIM = 32
MOBILE_FRIENDLY_GENRES = {"casual", "puzzles", "arcade", "match3", "kids", "for_girls", "balloons", "quiz"}
REASONS = ("не мой жанр", "реклама", "тормозит и баги", "неудобно на телефоне", "слишком сложно или скучно")


@dataclass
class WorldParams:
    hidden_taste: float = 0.85  # доля вкуса игры, не видная по публичным векторам
    hidden_quality: float = 0.6  # то же для качества
    taste_weight: float = 2.0  # вклад вкуса в полезность (в σ); веса подобраны калибровкой
    quality_weight: float = 1.5
    ads_weight: float = 0.5
    tech_weight: float = 0.5
    mobile_weight: float = 1.0
    difficulty_weight: float = 0.8
    strictness_sd: float = 0.5  # разброс строгости игроков
    noise_sd: float = 1.5  # непредсказуемое: настроение, случай
    like_rate_random: float = 0.32  # доля понравившихся среди случайных игр каталога
    card_taste_weight: float = 6.0  # насколько по карточке видно «моё / не моё»: сильный отбор по вкусу
    card_noise_sd: float = 1.0  # насколько карточка обманчива
    card_quality_weight: float = 0.4  # рейтинг на карточке виден
    interest_rate_random: float = 0.15  # доля «интересно» среди случайных карточек
    user_taste_noise: float = 0.5  # отличие вкуса игрока от среднего по его истории


@dataclass
class World:
    params: WorldParams
    app_ids: np.ndarray
    public_taste: np.ndarray  # n × D: то, что видно по публичным данным
    taste: np.ndarray  # n × D: истинный вкус игры
    quality: np.ndarray  # истинное качество, z
    public_quality: np.ndarray  # байесовское среднее оценок, z
    ads: np.ndarray  # плотность рекламы, z (телеметрия платформы)
    tech: np.ndarray  # технические проблемы, z (телеметрия)
    mobile_ok: np.ndarray  # 0/1
    difficulty: np.ndarray  # 0..1
    popularity: np.ndarray  # log-популярность 0..1 (реальная)
    genre_names: list[list[str]]
    taste_scale: float = 1.0  # σ скалярного произведения вкусов по случайным парам
    like_shift: float = 0.0  # подобран так, чтобы доля понравившихся случайных игр = like_rate_random
    interest_shift: float = 0.0
    rng: np.random.Generator = field(default_factory=lambda: np.random.default_rng(0))

    @property
    def n_items(self) -> int:
        return len(self.app_ids)


@dataclass
class Users:
    taste: np.ndarray  # m × D
    public_taste: np.ndarray  # m × D: что видно по истории реального игрока
    mobile: np.ndarray  # 0/1
    ad_sensitivity: np.ndarray
    skill: np.ndarray
    strictness: np.ndarray
    genres: list[list[str]]  # что выбрали бы на онбординге
    ids: np.ndarray | None = None  # глобальные номера игроков — для общих случайных чисел в подвыборках

    def __post_init__(self) -> None:
        if self.ids is None:
            self.ids = np.arange(len(self.mobile))

    def __len__(self) -> int:
        return len(self.mobile)

    def subset(self, idx: np.ndarray) -> Users:
        return Users(
            self.taste[idx], self.public_taste[idx], self.mobile[idx], self.ad_sensitivity[idx],
            self.skill[idx], self.strictness[idx], [self.genres[i] for i in idx], self.ids[idx],
        )  # fmt: skip


def _unit(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-12)


def _mix(public: np.ndarray, hidden_share: float, rng: np.random.Generator) -> np.ndarray:
    """Истинное = видимое + скрытое; hidden_share — доля дисперсии скрытой части."""
    z = (public - public.mean()) / (public.std() + 1e-12)
    return np.sqrt(1 - hidden_share) * z + np.sqrt(hidden_share) * rng.standard_normal(len(z))


def make_world(
    vectors: np.ndarray,
    quality_z: np.ndarray,
    popularity: np.ndarray,
    app_ids: np.ndarray,
    genre_names: list[list[str]],
    params: WorldParams | None = None,
    seed: int = 0,
) -> World:
    p = params or WorldParams()
    rng = np.random.default_rng(seed)
    n = len(app_ids)
    dim = min(TASTE_DIM, vectors.shape[1], n - 1)
    public = _unit(PCA(dim, random_state=seed).fit_transform(vectors))
    hidden = _unit(rng.standard_normal((n, dim)))
    taste = _unit(np.sqrt(1 - p.hidden_taste) * public + np.sqrt(p.hidden_taste) * hidden)
    quality = _mix(quality_z, p.hidden_quality, rng)
    ads = -0.4 * quality + np.sqrt(1 - 0.16) * rng.standard_normal(n)
    tech = -0.3 * quality + np.sqrt(1 - 0.09) * rng.standard_normal(n)
    friendly = np.array([bool(MOBILE_FRIENDLY_GENRES & set(g)) for g in genre_names])
    mobile_ok = (rng.random(n) < np.where(friendly, 0.85, 0.55)).astype(float)
    difficulty = rng.beta(2, 2, n)
    w = World(
        p, app_ids, public, taste, quality, (quality_z - quality_z.mean()) / (quality_z.std() + 1e-12),
        ads, tech, mobile_ok, difficulty, popularity, genre_names, rng=rng,
    )  # fmt: skip
    a, b = rng.integers(0, n, 20000), rng.integers(0, n, 20000)
    w.taste_scale = float(np.std((taste[a] * taste[b]).sum(1)))
    return w


def make_users(world: World, histories: list[np.ndarray], genres: list[list[str]], seed: int = 0) -> Users:
    """Игроки по историям реальных игроков: вкус — среднее истинных векторов их игр плюс личная поправка."""
    rng = np.random.default_rng(seed)
    p = world.params
    public = _unit(np.stack([world.public_taste[h].mean(0) for h in histories]))
    base = _unit(np.stack([world.taste[h].mean(0) for h in histories]))
    taste = _unit(base + p.user_taste_noise * _unit(rng.standard_normal(base.shape)))
    m = len(histories)
    return Users(
        taste=taste,
        public_taste=public,
        mobile=(rng.random(m) < 0.6).astype(float),
        ad_sensitivity=rng.lognormal(0, 0.4, m),
        skill=rng.random(m),
        strictness=rng.normal(0, p.strictness_sd, m),
        genres=genres,
    )


def components(world: World, users: Users, u: np.ndarray, items: np.ndarray) -> dict[str, np.ndarray]:
    """Слагаемые полезности (без шума и сдвига) для пар (u[k], items[k])."""
    p = world.params
    taste = (users.taste[u] * world.taste[items]).sum(1) / world.taste_scale
    return {
        "taste": p.taste_weight * taste,
        "quality": p.quality_weight * world.quality[items],
        "ads": -p.ads_weight * users.ad_sensitivity[u] * world.ads[items],
        "tech": -p.tech_weight * world.tech[items],
        "mobile": -p.mobile_weight * users.mobile[u] * (1 - world.mobile_ok[items]),
        "difficulty": -p.difficulty_weight * 3 * np.abs(world.difficulty[items] - users.skill[u]),
        "strictness": -users.strictness[u],
    }


def pair_noise(u: np.ndarray, items: np.ndarray, salt: int) -> np.ndarray:
    """Стандартный нормальный шум, детерминированный для пары (игрок, игра): общие случайные числа.

    Одна и та же пара получает одно и то же «настроение» в любом сценарии, поэтому парные сравнения
    сценариев ловят разницу в 1 п.п. без шума от разных розыгрышей."""
    x = (np.asarray(u, np.uint64) * np.uint64(0x9E3779B97F4A7C15)) ^ (
        np.asarray(items, np.uint64) * np.uint64(0xBF58476D1CE4E5B9) + np.uint64(salt)
    )
    with np.errstate(over="ignore"):
        for shift, mult in ((30, 0xBF58476D1CE4E5B9), (27, 0x94D049BB133111EB)):  # splitmix64
            x = (x ^ (x >> np.uint64(shift))) * np.uint64(mult)
        x ^= x >> np.uint64(31)
    a = ((x >> np.uint64(11)).astype(np.float64) + 0.5) / 2.0**53
    b = (((x * np.uint64(0x2545F4914F6CDD1D)) >> np.uint64(11)).astype(np.float64) + 0.5) / 2.0**53
    return np.sqrt(-2 * np.log(a)) * np.cos(2 * np.pi * b)  # Бокс — Мюллер


def utility(
    world: World, users: Users, u: np.ndarray, items: np.ndarray, noise: bool = True, common: bool = False
) -> np.ndarray:
    """common=True — шум общий для пары (игрок, игра) во всех сценариях (для оценки), иначе — новый."""
    total = sum(components(world, users, u, items).values()) + world.like_shift
    if noise:
        eps = pair_noise(users.ids[u], items, 1) if common else world.rng.standard_normal(len(u))
        total = total + world.params.noise_sd * eps
    return total


def appeal(world: World, users: Users, u: np.ndarray, items: np.ndarray, common: bool = False) -> np.ndarray:
    """Что игрок видит на карточке: вкус по обложке и жанрам, рейтинг; техника и реклама не видны."""
    p = world.params
    taste = (users.taste[u] * world.taste[items]).sum(1) / world.taste_scale
    noise = p.card_noise_sd * (pair_noise(users.ids[u], items, 2) if common else world.rng.standard_normal(len(u)))
    return (
        p.card_taste_weight * taste + p.card_quality_weight * world.public_quality[items] + noise + world.interest_shift
    )


def calibrate_shifts(world: World, users: Users, samples: int = 200000) -> None:
    """Сдвиги так, чтобы на случайных парах доли «понравилась» и «интересно» были как в параметрах."""
    rng = np.random.default_rng(1)
    u = rng.integers(0, len(users), samples)
    i = rng.integers(0, world.n_items, samples)
    world.like_shift = world.interest_shift = 0.0
    world.like_shift = -float(np.quantile(utility(world, users, u, i), 1 - world.params.like_rate_random))
    world.interest_shift = -float(np.quantile(appeal(world, users, u, i), 1 - world.params.interest_rate_random))


def reason(world: World, users: Users, u: np.ndarray, items: np.ndarray, honesty: float = 0.7) -> np.ndarray:
    """Причина «не понравилось»: самое отрицательное слагаемое; с вероятностью 1 − honesty — случайная."""
    c = components(world, users, u, items)
    keys = ["taste", "ads", "tech", "mobile", "difficulty"]
    worst = np.argmin(np.column_stack([c[k] for k in keys]), axis=1)
    random = world.rng.integers(0, len(keys), len(u))
    return np.where(world.rng.random(len(u)) < honesty, worst, random)
