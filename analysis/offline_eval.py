"""Офлайн-оценка: персональная выдача против базовой на историях игроков Яндекс Игр.

Запуск из корня репо (нужны CSV скрапера в data/export/, около минуты):
    python analysis/offline_eval.py

Протоколы:
  static  — первые 10 игр истории игрока (по last_played_at) считаем отмеченными «интересно»,
            ранжируем остальной каталог и проверяем, попали ли наверх игры, сыгранные потом.
  session — имитация продукта: онбординг по двум любимым жанрам игрока, затем 60 карточек по одной.
            «Интересно», если игра есть в истории игрока, иначе «неинтересно»; профиль обновляется
            после каждого ответа. Оценка пессимистичная: несыгранная игра не значит неинтересная.

Все методы ранжируют одинаково: score = <вектор игры, профиль> + POP_WEIGHT * популярность,
профиль = среднее векторов «интересно» − NEG_WEIGHT * среднее векторов «неинтересно».
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

DATA = Path(__file__).resolve().parent.parent / "data" / "export"
SEEDS = 10  # «интересно» в статическом протоколе
CARDS = 60  # карточек в сессии
MIN_HISTORY = 20  # игроков с короткой историей не берём в тест
POP_WEIGHT = 1.0  # подобрано на сетке 0–2.5
NEG_WEIGHT = 1.0  # подобрано на сетке 0–1
HEAD = 200  # «голова» популярности для метрики по хвосту


def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    games = pd.read_csv(
        DATA / "games.csv",
        usecols=["app_id", "title", "description", "rating_count", "age_rating", "in_catalog", "catalog_rank"],
    )
    # 18+ в истории игроков нет совсем (нужна авторизация), в выдачу их тоже не берём
    games = games[(games.in_catalog == 1) & (games.age_rating != "18+")].reset_index(drop=True)
    cats = pd.read_csv(DATA / "game_categories.csv").merge(pd.read_csv(DATA / "categories.csv"), on="category_id")
    tags = pd.read_csv(DATA / "game_tags.csv").merge(pd.read_csv(DATA / "tags.csv"), on="tag_id")
    plays = pd.read_csv(DATA / "player_games.csv", parse_dates=["last_played_at"])
    return games, cats, tags, plays[plays.app_id.isin(games.app_id)]


def genre_matrix(games: pd.DataFrame, cats: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    idx = pd.Series(np.arange(len(games)), index=games.app_id)
    cats = cats[cats.app_id.isin(idx.index)]
    codes, names = pd.factorize(cats.name)
    m = sp.csr_matrix((np.ones(len(cats)), (idx[cats.app_id].to_numpy(), codes)), shape=(len(games), len(names)))
    return normalize(m).toarray(), list(names)


def content_vectors(games: pd.DataFrame, cats: pd.DataFrame, tags: pd.DataFrame, dim: int = 256) -> np.ndarray:
    """TF-IDF по названию и описанию + жанры и теги, сжатые LSA до плотных векторов.

    Теги, которые стоят у трети каталога и больше («бесплатные», «без скачивания»), — SEO-шум, их выкидываем.
    """
    noisy = set(tags.groupby("tag_id").app_id.nunique().loc[lambda s: s > len(games) / 3].index)
    useful = tags[~tags.tag_id.isin(noisy)]
    tag_txt = useful.assign(t=lambda d: "tag_" + d.tag_id.astype(str)).groupby("app_id").t.agg(" ".join)
    cat_txt = cats.assign(t=lambda d: "genre_" + d.name).groupby("app_id").t.agg(" ".join)
    meta = games.app_id.map(cat_txt).fillna("") + " " + games.app_id.map(tag_txt).fillna("")
    text = games.title.fillna("") + ". " + games.description.fillna("")
    words = TfidfVectorizer(min_df=3, max_df=0.3, max_features=60000, ngram_range=(1, 2), sublinear_tf=True)
    meta_vec = TfidfVectorizer(token_pattern=r"\S+", min_df=2)
    m = normalize(sp.hstack([words.fit_transform(text), 1.5 * meta_vec.fit_transform(meta)]).tocsr())
    return normalize(TruncatedSVD(dim, random_state=0).fit_transform(m))


def cf_vectors(train: pd.DataFrame, idx: pd.Series, n_items: int, dim: int = 128) -> np.ndarray:
    """PureSVD по матрице игрок × игра обучающих игроков: игры, в которые играют одни и те же люди, рядом."""
    _, ucodes = np.unique(train.nickname, return_inverse=True)
    m = sp.csr_matrix((np.ones(len(train)), (ucodes, idx[train.app_id].to_numpy())), shape=(ucodes.max() + 1, n_items))
    svd = TruncatedSVD(dim, random_state=0).fit(normalize(m))
    return normalize(svd.components_.T * svd.singular_values_)


def rank(vecs: np.ndarray | None, pop: np.ndarray, liked: list[int], disliked: list[int], seed=None) -> np.ndarray:
    if vecs is None:
        return pop.copy()
    prof = np.zeros(vecs.shape[1]) if seed is None else seed.copy()
    if liked:
        prof += vecs[liked].mean(0)
    if disliked:
        prof -= NEG_WEIGHT * vecs[disliked].mean(0)
    return vecs @ prof + POP_WEIGHT * pop


def static_protocol(vecs, pop, pop_pct, head, tests) -> dict[str, float]:
    hr, ndcg, tail, pops, covered = [], [], [], [], set()
    for seeds, targets in tests:
        s = rank(vecs, pop, seeds, [])
        s[seeds] = -np.inf
        top = np.argpartition(-s, 10)[:10]
        top = top[np.argsort(-s[top])]
        t = set(targets)
        hits = [i in t for i in top]
        hr.append(any(hits))
        ideal = sum(1 / np.log2(j + 2) for j in range(min(len(t), 10)))
        ndcg.append(sum(h / np.log2(j + 2) for j, h in enumerate(hits)) / ideal)
        pops.append(pop_pct[top].mean())
        covered.update(top.tolist())
        if t - head:  # хвост: «голову» убираем из выдачи и из ответов
            s[list(head)] = -np.inf
            tail.append(bool((t - head).intersection(np.argpartition(-s, 10)[:10].tolist())))
    return {
        "HR@10": np.mean(hr),
        "NDCG@10": np.mean(ndcg),
        "HR@10 в хвосте": np.mean(tail),
        "популярность топ-10, перцентиль": np.mean(pops),
        "игр в выдачах": len(covered),
    }


def session_protocol(vecs, pop, history: set[int], onboarding: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    genre_items, top_in_genres = onboarding
    if vecs is None:  # базовая выдача с онбордингом — популярное в выбранных жанрах
        s = np.full(len(pop), -10.0)
        s[genre_items] = pop[genre_items]
        return np.array([i in history for i in np.argsort(-s)[:CARDS]])
    seed = vecs[top_in_genres].mean(0)
    liked, disliked, shown, hits = [], [], [], []
    for _ in range(CARDS):
        s = rank(vecs, pop, liked, disliked, seed)
        s[shown] = -np.inf
        g = int(np.argmax(s))
        shown.append(g)
        hits.append(g in history)
        (liked if hits[-1] else disliked).append(g)
    return np.array(hits)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=2000, help="тестовых игроков для static")
    ap.add_argument("--session-users", type=int, default=500, help="из них — для session")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    t0 = time.time()

    games, cats, tags, plays = load()
    n = len(games)
    idx = pd.Series(np.arange(n), index=games.app_id)
    rng = np.random.default_rng(args.seed)
    hist_len = plays.groupby("nickname").size()
    eligible = hist_len[hist_len >= MIN_HISTORY].index.to_numpy()
    test_users = set(rng.choice(eligible, size=min(args.users, len(eligible)), replace=False))
    train = plays[~plays.nickname.isin(test_users)]
    test = plays[plays.nickname.isin(test_users)].sort_values(["nickname", "last_played_at"])

    counts = np.bincount(idx[train.app_id].to_numpy(), minlength=n).astype(float)
    pop = np.log1p(counts) / np.log1p(counts).max()
    pop_pct = pd.Series(counts).rank(pct=True).to_numpy()
    head = set(np.argsort(-counts)[:HEAD].tolist())

    genres, genre_names = genre_matrix(games, cats)
    casual = genre_names.index("casual")
    tests, histories, onboardings = [], [], []
    for _, g in test.groupby("nickname"):
        items = idx[g.app_id].to_list()
        tests.append((items[:SEEDS], items[SEEDS:]))
        histories.append(set(items))
        # онбординг: игрок выбирает два своих самых частых жанра, кроме «Казуальных» (они у половины каталога)
        weight = genres[items].sum(0)
        weight[casual] = 0
        chosen = np.zeros(len(genre_names))
        chosen[np.argsort(-weight)[:2]] = 1
        in_genres = np.flatnonzero(genres @ chosen > 0)
        onboardings.append((in_genres, in_genres[np.argsort(-counts[in_genres])[:50]]))

    content = content_vectors(games, cats, tags)
    cf = cf_vectors(train, idx, n)
    methods = {
        "базовая: популярность": None,
        "жанры": genres,
        "контент (описание, жанры, теги)": content,
        "коллаборативные (SVD)": cf,
        "гибрид: контент + коллаборативные": np.hstack([content, cf]) / np.sqrt(2),
    }
    print(f"игр {n}, игроков в обучении {train.nickname.nunique()}, в тесте {len(tests)}  [{time.time() - t0:.0f} с]")

    static, session = [], []
    for name, vecs in methods.items():
        static.append({"метод": name, **static_protocol(vecs, pop, pop_pct, head, tests)})
        hits = np.array(
            [
                session_protocol(vecs, pop, h, o)
                for h, o in zip(histories[: args.session_users], onboardings[: args.session_users], strict=True)
            ]
        )
        session.append(
            {
                "метод": name,
                "карточки 1–10": hits[:, :10].sum(1).mean(),
                "11–30": hits[:, 10:30].sum(1).mean(),
                "31–60": hits[:, 30:].sum(1).mean(),
                "всего из 60": hits.sum(1).mean(),
            }
        )
        print(f"  {name} [{time.time() - t0:.0f} с]")

    pd.set_option("display.width", 200)
    print(f"\nstatic: {SEEDS} игр «интересно» → угадать следующие ({len(tests)} игроков)")
    print(pd.DataFrame(static).round(3).to_string(index=False))
    print(f"\nsession: онбординг по 2 жанрам и {CARDS} карточек, среднее число «интересно» ({len(hits)} игроков)")
    print(pd.DataFrame(session).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
