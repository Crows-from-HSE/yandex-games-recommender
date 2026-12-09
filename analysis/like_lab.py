"""Эксперимент #14: что предсказывает «понравится» (4–5★ против 1–2★) лучше, чем сейчас.

Запуск из корня репо (нужны CSV скрапера в data/export/, ~10 мин):
    uv run python analysis/like_lab.py

Авторы отзывов делятся на три непересекающиеся группы: 5 000 тестовых (те же, что в evaluate --reviews),
LIKE_TRAIN авторов для обучения модели «понравится» и все остальные — для векторов по оценкам. Иначе признаки
вкуса по оценкам были бы «подсмотренными» для тех, на ком учится модель.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.decomposition import TruncatedSVD
from sklearn.preprocessing import normalize

from recommender.build import build
from recommender.data import load, load_reviews
from recommender.evaluate import ReviewUser, review_users, split
from recommender.model import rank_scores
from recommender.rerank import FEATURES, Context, features

DATA = Path("data/export")
LIKE_TRAIN = 10000
LIKE_DIM = 64
log = logging.getLogger("like_lab")


def like_vectors(signed: pd.DataFrame, games: pd.DataFrame, dim: int = LIKE_DIM) -> np.ndarray:
    """SVD матрицы «автор × игра» со знаком: +1 за 4–5★, −1 за 1–2★. Строка — вектор «кому нравится»."""
    row = pd.Series(np.arange(len(games)), index=games.app_id)
    signed = signed[signed.app_id.isin(row.index)]
    _, users = np.unique(signed.user.to_numpy(), return_inverse=True)
    m = sp.csr_matrix((signed.value.to_numpy(float), (users, row[signed.app_id].to_numpy())))
    m.resize((users.max() + 1, len(games)))
    svd = TruncatedSVD(dim, random_state=0).fit(normalize(m))
    return normalize(svd.components_.T * svd.singular_values_).astype(np.float32)


def quality(games: pd.DataFrame) -> pd.DataFrame:
    s = games[["score_1", "score_2", "score_3", "score_4", "score_5"]].fillna(0).to_numpy(float)
    n = s.sum(1)
    share = s / np.maximum(n, 1)[:, None]
    mean = (s * np.arange(1, 6)).sum(1) / np.maximum(n, 1)
    prior, m = 4.0, 20  # байесовское среднее: у игр с 10–30 оценками не верим крайностям, скрытые (< 10) — априорное
    return pd.DataFrame(
        {
            "q_mean": np.where(n > 0, mean, np.nan),
            "q_bayes": (s * np.arange(1, 6)).sum(1) / (n + m) + prior * m / (n + m),
            "q_share1": np.where(n > 0, share[:, 0], np.nan),
            "q_share5": np.where(n > 0, share[:, 4], np.nan),
            "q_polar": np.where(n > 0, share[:, 0] + share[:, 4], np.nan),
            "q_log_n": np.log1p(n),
        }
    )


LIKE_FEATURES = ["like_like_mean", "like_like_max", "like_dis_mean", "like_dis_max"]


def like_sims(lv: np.ndarray, rows: np.ndarray, liked: list[int], disliked: list[int]) -> np.ndarray:
    out = []
    for ctx in (liked, disliked):
        if ctx:
            s = lv[rows] @ lv[ctx].T
            out += [s.mean(1), s.max(1)]
        else:
            out += [np.full(len(rows), np.nan)] * 2
    return np.column_stack(out)


def all_features(rec, lv, q: np.ndarray, u: ReviewUser, rows: np.ndarray) -> np.ndarray:
    ctx = Context(rec.rows(u.liked), rec.rows(u.disliked), [], rec.rows(u.order))
    formula = rank_scores(rec.vectors, rec.pop, ctx.liked, ctx.disliked)
    return np.hstack([features(rec, ctx, rows, formula), like_sims(lv, rows, ctx.liked, ctx.disliked), q[rows]])


def auc(users: list[ReviewUser], rec, score) -> float:
    out = []
    for u in users:
        pos, neg = np.array(rec.rows(u.pos)), np.array(rec.rows(u.neg))
        if not len(pos) or not len(neg):
            continue
        s = score(u, np.concatenate([pos, neg]))
        sp_, sn = s[: len(pos), None], s[None, len(pos) :]
        out.append(((sp_ > sn) + 0.5 * (sp_ == sn)).mean())
    return round(float(np.mean(out)), 4)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    t0 = time.time()
    ds = load(DATA)
    train, _, _ = split(ds, 2000, 0, 5000)  # векторы сервиса — как в evaluate --ranker
    rec = build(train)
    games = pd.read_csv(DATA / "games.csv").set_index("app_id").loc[[g["app_id"] for g in rec.games]].reset_index()
    qdf = quality(games)
    q = qdf.to_numpy(np.float32)

    reviews = load_reviews(DATA, ds.games)
    test_users = review_users(reviews, 5000, 0)
    test_authors = {u.author for u in test_users}
    train_users = review_users(reviews, LIKE_TRAIN, 1, exclude=test_authors)
    held = test_authors | {u.author for u in train_users}
    log.info("авторов: тест %d, обучение модели %d [%.0f с]", len(test_users), len(train_users), time.time() - t0)

    # векторы по оценкам: все остальные авторы + оценки игроков из игровых профилей
    pr = pd.read_csv(DATA / "player_reviews.csv", usecols=["nickname", "app_id", "score"])
    signed = pd.concat(
        [
            reviews[~reviews.author_id.isin(held)].assign(user="u:" + reviews.author_id, r=reviews.rating),
            pr.assign(user="p:" + pr.nickname, r=pr.score),
        ]
    )[["user", "app_id", "r"]]
    signed = signed[signed.r != 3].assign(value=lambda d: np.where(d.r >= 4, 1.0, -1.0))
    lv = like_vectors(signed, games)
    log.info("векторы по оценкам %s из %d оценок [%.0f с]", lv.shape, len(signed), time.time() - t0)

    rating = np.nan_to_num(rec.rating, nan=np.nanmean(rec.rating))
    results = {
        "популярность": auc(test_users, rec, lambda u, r: rec.pop[r]),
        "средний рейтинг": auc(test_users, rec, lambda u, r: rating[r]),
        "байесовское среднее по score_1..5": auc(test_users, rec, lambda u, r: qdf.q_bayes.to_numpy()[r]),
        "доля единиц (меньше — лучше)": auc(test_users, rec, lambda u, r: -np.nan_to_num(qdf.q_share1.to_numpy()[r])),
        "вкус по сыгранному (векторы сервиса)": auc(
            test_users,
            rec,
            lambda u, r: rank_scores(rec.vectors, rec.pop, rec.rows(u.liked), rec.rows(u.disliked), pop_weight=0)[r],
        ),
        "вкус по оценкам (новые векторы)": auc(
            test_users,
            rec,
            lambda u, r: np.nan_to_num(like_sims(lv, r, rec.rows(u.liked), rec.rows(u.disliked)) @ [1, 0, -1, 0]),
        ),
    }

    # модель «понравится»: группа = вторая половина отзывов автора, метка = оценка − 1
    names = FEATURES + LIKE_FEATURES + list(qdf.columns)
    xs, ys, groups = [], [], []
    for u in train_users:
        pairs = [(rec.row[a], r) for a, r in u.second if a in rec.row]
        if len(pairs) < 2:
            continue
        rows = np.array([p[0] for p in pairs])
        xs.append(all_features(rec, lv, q, u, rows))
        ys.append(np.array([p[1] for p in pairs], float) - 1)
        groups.append(len(rows))
    x, y, group = np.vstack(xs), np.concatenate(ys), np.array(groups)
    log.info("обучение: %d групп, %d строк [%.0f с]", len(group), len(y), time.time() - t0)

    def fit(cols: list[str]):
        idx = [names.index(c) for c in cols]
        rng = np.random.default_rng(0)
        valid = rng.random(len(group)) < 0.2
        rv = np.repeat(valid, group)
        m = lgb.LGBMRanker(
            objective="lambdarank", n_estimators=3000, learning_rate=0.03, num_leaves=31, min_child_samples=50,
            subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1,
        )  # fmt: skip
        m.fit(
            x[~rv][:, idx], y[~rv], group=group[~valid],
            eval_X=(x[rv][:, idx],), eval_y=(y[rv],), eval_group=[group[valid]], eval_at=[5],
            callbacks=[lgb.early_stopping(100, verbose=False)], feature_name=cols,
        )  # fmt: skip
        score = lambda u, r: m.predict(all_features(rec, lv, q, u, r)[:, idx])  # noqa: E731
        return m, auc(test_users, rec, score)

    for label, cols in [
        ("модель: признаки реранкера", FEATURES),
        ("модель: + распределение оценок", FEATURES + list(qdf.columns)),
        ("модель: + вкус по оценкам", FEATURES + LIKE_FEATURES),
        ("модель: всё", names),
        ("модель: только вкус по оценкам и качество", LIKE_FEATURES + list(qdf.columns)),
    ]:
        m, a = fit(cols)
        results[label] = a
        if cols == names:
            gain = m.booster_.feature_importance("gain")
            top = sorted(zip(cols, gain / gain.sum(), strict=True), key=lambda t: -t[1])[:12]
            log.info("важность: %s", ", ".join(f"{c} {v:.2f}" for c, v in top))
        log.info("%s: %.4f [%.0f с]", label, a, time.time() - t0)

    print("\nAUC «4–5★ выше 1–2★» на 5 000 тестовых авторах:")
    for k, v in results.items():
        print(f"  {v:.4f}  {k}")


if __name__ == "__main__":
    main()
