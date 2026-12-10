"""Реранкер (#12): LightGBM lambdarank переупорядочивает кандидатов, которых отобрала формула.

Признаки кандидата описывают, насколько он похож на «интересно» и «неинтересно» игрока отдельно по историям
игроков (cf) и по описанию, жанрам и тегам (content), насколько он популярен и нов, на каком шаге сессии мы
находимся и не повторяет ли он только что показанное. Метка — сыграл ли игрок в эту игру.

Обучающие данные — имитация сессий (как в evaluate.session_protocol) и группы «вернувшийся игрок» по первым
играм истории (#26) на игроках, которых нет ни в обучении векторов, ни в тесте: иначе сходства по cf для них
были бы «подсмотренными».
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .evaluate import TestUser
    from .model import Recommender

log = logging.getLogger(__name__)

FEATURES = [
    "formula",  # скор формулы: близость к профилю + популярность
    "formula_rank",  # место кандидата в формуле
    "cf_like_mean",
    "cf_like_max",
    "cf_dis_mean",
    "cf_dis_max",
    "ct_like_mean",
    "ct_like_max",
    "ct_dis_mean",
    "ct_dis_max",
    "seed_sim",  # близость к старту по выбранным жанрам
    "in_genres",  # игра из выбранных жанров
    "liked_genre_share",  # доля «интересно» с общим жанром
    "pop",
    "rating",
    "log_rating_count",
    "age_days",
    "has_cf",  # есть ли у игры история игроков
    "n_liked",
    "n_disliked",
    "step",  # сколько карточек уже показано
    "recent_max_sim",  # сходство с последними показанными
    "same_dev_last",  # тот же разработчик, что у предыдущей карточки
    # Доля девушек среди игроков игры (#16). Пол самого игрока проверяли — не помогает (docs/dataset.md).
    "item_female_share",
    "seq_score",  # SASRec: насколько игра похожа на следующую после «интересно» по порядку (#24)
    "seq_rank",  # место игры в выдаче SASRec
]
MODEL_FILE = "ranker.txt"


@dataclass
class Context:
    """Состояние сессии в строках каталога."""

    liked: list[int] = field(default_factory=list)
    disliked: list[int] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    shown: list[int] = field(default_factory=list)  # в порядке показа
    seq: np.ndarray | None = None  # оценки SASRec по «интересно» в порядке ответов (#24), если модель есть


def _seq_features(ctx: Context, rows: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    if ctx.seq is None:
        nan = np.full(n, np.nan, dtype=np.float32)
        return nan, nan
    rank = np.empty(len(ctx.seq), dtype=np.float32)
    rank[np.argsort(-ctx.seq, kind="stable")] = np.arange(len(ctx.seq))
    return ctx.seq[rows], rank[rows]


def _sims(part: np.ndarray, rows: np.ndarray, ctx_rows: list[int]) -> tuple[np.ndarray, np.ndarray]:
    if not ctx_rows:
        nan = np.full(len(rows), np.nan, dtype=np.float32)
        return nan, nan
    s = part[rows] @ part[ctx_rows].T
    return s.mean(axis=1), s.max(axis=1)


def features(rec: Recommender, ctx: Context, rows: np.ndarray, formula: np.ndarray) -> np.ndarray:
    """Матрица len(rows) × len(FEATURES). formula — сырые скоры формулы по всему каталогу."""
    order = np.argsort(-formula, kind="stable")
    rank = np.empty(len(formula), dtype=np.float32)
    rank[order] = np.arange(len(formula))
    cf_like = _sims(rec.cf_part, rows, ctx.liked)
    cf_dis = _sims(rec.cf_part, rows, ctx.disliked)
    ct_like = _sims(rec.content_part, rows, ctx.liked)
    ct_dis = _sims(rec.content_part, rows, ctx.disliked)
    seed = rec.genre_seed(ctx.genres)
    seed_sim = rec.vectors[rows] @ seed if seed is not None else np.full(len(rows), np.nan)
    in_genres = np.isin(rows, rec.genre_rows(ctx.genres)).astype(np.float32)
    if ctx.liked:
        liked_genre_share = ((rec.genre_onehot[rows] @ rec.genre_onehot[ctx.liked].T) > 0).mean(axis=1)
    else:
        liked_genre_share = np.full(len(rows), np.nan)
    recent = ctx.shown[-5:]
    recent_max = (rec.vectors[rows] @ rec.vectors[recent].T).max(axis=1) if recent else np.full(len(rows), np.nan)
    last_dev = rec.developer[ctx.shown[-1]] if ctx.shown else -1
    same_dev = ((rec.developer[rows] == last_dev) & (last_dev >= 0)).astype(np.float32)
    n = len(rows)
    cols = [
        formula[rows],
        rank[rows],
        *cf_like,
        *cf_dis,
        *ct_like,
        *ct_dis,
        seed_sim,
        in_genres,
        liked_genre_share,
        rec.pop[rows],
        rec.rating[rows],
        rec.log_rating_count[rows],
        rec.age_days[rows],
        rec.has_cf[rows],
        np.full(n, len(ctx.liked)),
        np.full(n, len(ctx.disliked)),
        np.full(n, len(ctx.shown)),
        recent_max,
        same_dev,
        rec.female_share[rows],
        *_seq_features(ctx, rows, n),
    ]
    return np.column_stack(cols).astype(np.float32)


class Ranker:
    def __init__(self, booster):
        self.booster = booster

    def predict(self, x: np.ndarray) -> np.ndarray:
        return self.booster.predict(x, num_threads=1)

    def save(self, out: Path) -> None:
        self.booster.save_model(str(out / MODEL_FILE))

    @classmethod
    def load(cls, path: Path) -> Ranker | None:
        file = path / MODEL_FILE
        if not file.exists():
            return None
        import lightgbm as lgb

        return cls(lgb.Booster(model_file=str(file)))

    def importance(self) -> list[tuple[str, float]]:
        gain = self.booster.feature_importance(importance_type="gain")
        total = gain.sum() or 1.0
        return sorted(zip(FEATURES, gain / total, strict=True), key=lambda x: -x[1])


@dataclass
class TrainingData:
    x: np.ndarray
    y: np.ndarray
    group: np.ndarray  # размеры групп подряд: одна группа = кандидаты одного шага сессии
    users: np.ndarray  # номер игрока для каждой группы, чтобы делить на обучение и валидацию

    def without(self, names: list[str]) -> TrainingData:
        """Те же данные, но признаки names — пропуски: модель их не увидит (абляция)."""
        x = self.x.copy()
        x[:, [FEATURES.index(n) for n in names]] = np.nan
        return TrainingData(x, self.y, self.group, self.users)

    @classmethod
    def concat(cls, parts: list[TrainingData]) -> TrainingData:
        """Склейка выборок одних и тех же игроков (номера игроков общие, валидация делится по ним)."""
        return cls(
            np.vstack([p.x for p in parts]),
            np.concatenate([p.y for p in parts]),
            np.concatenate([p.group for p in parts]),
            np.concatenate([p.users for p in parts]),
        )

    def save(self, path: Path) -> None:
        np.savez_compressed(path, x=self.x, y=self.y, group=self.group, users=self.users)

    @classmethod
    def load(cls, path: Path) -> TrainingData:
        d = np.load(path)
        return cls(d["x"], d["y"], d["group"], d["users"])


def simulate(
    rec: Recommender, users: list[TestUser], cards: int = 60, steps: int = 12, negatives: int = 40, seed: int = 0
) -> TrainingData:
    """Имитация сессий текущей выдачей: на случайных шагах сохраняем кандидатов с признаками и метками."""
    rng = np.random.default_rng(seed)
    xs, ys, groups, owners = [], [], [], []
    t0 = time.time()
    for n, u in enumerate(users):
        history = set(rec.rows(u.history))
        record = set(rng.choice(cards, size=min(steps, cards), replace=False).tolist())
        liked, disliked, shown = [], [], []
        for step in range(cards):
            if step in record:
                cand, formula, ctx, _ = rec.candidates(liked, disliked, u.genres, shown)
                label = np.isin(cand, list(history))
                keep = _group(rng, label, negatives)
                if keep is not None:
                    xs.append(features(rec, ctx, cand[keep], formula))
                    ys.append(label[keep].astype(np.float32))
                    groups.append(len(keep))
                    owners.append(n)
            cards_ = rec.next(liked, disliked, u.genres, shown=shown)
            if not cards_:
                break
            a = cards_[0].app_id
            shown.append(a)
            (liked if rec.row[a] in history else disliked).append(a)
        if (n + 1) % 500 == 0:
            log.info("имитация: %d/%d игроков, %d групп, %.0f с", n + 1, len(users), len(groups), time.time() - t0)
    return TrainingData(np.vstack(xs), np.concatenate(ys), np.array(groups), np.array(owners))


def _group(rng: np.random.Generator, label: np.ndarray, negatives: int) -> np.ndarray | None:
    """Все положительные и negatives случайных отрицательных, вперемешку; None — если учить нечему."""
    if not label.any() or label.all():
        return None
    neg = np.flatnonzero(~label)
    keep = np.concatenate([np.flatnonzero(label), rng.choice(neg, min(negatives, len(neg)), False)])
    # перемешать: при равных скорах NDCG сохраняет исходный порядок, и «сначала все положительные»
    # завышает метрику необученной модели — ранняя остановка ломается
    return rng.permutation(keep)


HISTORY_PREFIXES = (1, 3, 5, 10, 15)


def history_groups(
    rec: Recommender,
    users: list[TestUser],
    prefixes: tuple[int, ...] = HISTORY_PREFIXES,
    negatives: int = 40,
    seed: int = 0,
) -> TrainingData:
    """Группы «вернувшийся игрок» (#26): первые k игр истории — «интересно», без онбординга и «неинтересно».

    Метка — сыграл ли игрок в кандидата потом. В имитации сессии такого состояния почти нет: там
    «интересно» из 60 карточек в среднем 7, остальное — «неинтересно». Номер игрока — как в simulate
    для того же списка users, чтобы при склейке валидация делилась по одним и тем же игрокам.
    """
    rng = np.random.default_rng(seed)
    xs, ys, groups, owners = [], [], [], []
    t0 = time.time()
    for n, u in enumerate(users):
        for k in prefixes:
            if len(u.history) <= k:
                break
            seeds = u.history[:k]
            cand, formula, ctx, _ = rec.candidates(seeds, [], [], seeds)
            label = np.isin(cand, rec.rows(u.history[k:]))
            keep = _group(rng, label, negatives)
            if keep is None:
                continue
            xs.append(features(rec, ctx, cand[keep], formula))
            ys.append(label[keep].astype(np.float32))
            groups.append(len(keep))
            owners.append(n)
        if (n + 1) % 1000 == 0:
            log.info("история: %d/%d игроков, %d групп, %.0f с", n + 1, len(users), len(groups), time.time() - t0)
    return TrainingData(np.vstack(xs), np.concatenate(ys), np.array(groups), np.array(owners))


def training_data(rec: Recommender, users: list[TestUser], seed: int = 0, cache: Path | None = None) -> TrainingData:
    """Обучающие данные реранкера по умолчанию: имитация сессий и группы «вернувшийся игрок» (#26).

    cache — путь-префикс без расширения: части кешируются в «<cache>-sessions.npz» и «<cache>-history.npz»
    (имитация сессий на 5 000 игроков занимает ~15 мин).
    """
    parts = []
    for name, make in (
        ("sessions", lambda: simulate(rec, users, seed=seed)),
        ("history", lambda: history_groups(rec, users, seed=seed)),
    ):
        path = cache.with_name(f"{cache.name}-{name}.npz") if cache else None
        if path and path.exists():
            log.info("обучающие данные реранкера из %s", path)
            parts.append(TrainingData.load(path))
            continue
        parts.append(make())
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            parts[-1].save(path)
    return TrainingData.concat(parts)


def train(data: TrainingData, valid_share: float = 0.2, seed: int = 0, **params) -> Ranker:
    """params перекрывают параметры LGBMRanker (в тестах — для крошечных данных)."""
    import lightgbm as lgb

    rng = np.random.default_rng(seed)
    users = np.unique(data.users)
    valid_users = set(rng.choice(users, size=max(1, int(len(users) * valid_share)), replace=False).tolist())
    is_valid = np.array([u in valid_users for u in data.users])
    row_valid = np.repeat(is_valid, data.group)
    settings = {
        "objective": "lambdarank",
        "n_estimators": 1000,
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_child_samples": 100,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "random_state": seed,
        "verbose": -1,
        **params,
    }
    model = lgb.LGBMRanker(**settings)
    model.fit(
        data.x[~row_valid],
        data.y[~row_valid],
        group=data.group[~is_valid],
        eval_X=(data.x[row_valid],),
        eval_y=(data.y[row_valid],),
        eval_group=[data.group[is_valid]],
        eval_at=[10],
        callbacks=[lgb.early_stopping(50, verbose=False)],
        feature_name=FEATURES,
    )
    log.info(
        "реранкер: %d деревьев, NDCG@10 на валидации %.4f",
        model.best_iteration_,
        model.best_score_["valid_0"]["ndcg@10"],
    )
    return Ranker(model.booster_)
