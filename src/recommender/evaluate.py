"""Офлайн-оценка персональной выдачи против базовой через тот же Recommender, что работает в сервисе.

Протоколы (подробно — docs/dataset.md):
  static   — первые SEEDS игр истории игрока считаем «интересно», ранжируем каталог и проверяем,
             попали ли наверх игры, сыгранные потом.
  session  — онбординг по двум любимым жанрам игрока, затем CARDS карточек по одной: «интересно»,
             если игра есть в истории, иначе «неинтересно». Оценка пессимистичная, но методы сравнимы.
  explicit — авторы отзывов с оценками 1–5: по первой половине отзывов (4–5★ — «интересно», 1–2★ —
             «неинтересно») ставит ли выдача игры, оценённые потом на 4–5★, выше игр на 1–2★ (AUC).

Игроки делятся на непересекающиеся группы: тест, обучение реранкера (если он есть) и все остальные —
обучение векторов. Авторы отзывов — отдельное пространство пользователей, в обучение не попадают.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from .build import build
from .data import Dataset
from .model import Recommender, _z, rank_scores
from .rerank import Context, Ranker
from .sequence import NumpySequence

log = logging.getLogger(__name__)

SEEDS = 10
CARDS = 60
MIN_HISTORY = 20
HEAD = 200  # «голова» популярности для метрики по хвосту
SKIP_GENRES = {"casual"}  # «Казуальные» у половины каталога, на онбординге о вкусе почти ничего не говорят
PHASES = ((0, 10), (10, 30), (30, CARDS))
NEAR_DUP = 0.7  # сходство «почти клон»: дрифты на BMW между собой 0,72–0,86
MIN_REVIEWS = 6  # автор отзывов попадает в explicit, если у него столько отзывов и есть и 4–5★, и 1–2★


@dataclass
class TestUser:
    history: list[int]  # app_id по времени
    genres: list[str]  # что игрок выбрал бы на онбординге


@dataclass
class ReviewUser:
    liked: list[int]  # app_id из первой половины отзывов, 4–5★
    disliked: list[int]  # 1–2★
    order: list[int]  # вся первая половина по времени — «показанные»
    pos: list[int]  # вторая половина, 4–5★
    neg: list[int]  # вторая половина, 1–2★
    author: str = ""
    second: list[tuple[int, int]] | None = None  # вся вторая половина: (app_id, оценка), для обучения


def pick_users(ds: Dataset, n: int, seed: int, exclude: set[str] = frozenset()) -> set[str]:
    rng = np.random.default_rng(seed)
    lengths = ds.plays.groupby("nickname").size()
    eligible = np.array(sorted(set(lengths[lengths >= MIN_HISTORY].index) - set(exclude)))
    return set(rng.choice(eligible, size=min(n, len(eligible)), replace=False).tolist())


def make_users(plays: pd.DataFrame, genres: pd.DataFrame) -> list[TestUser]:
    genre_names = genres.groupby("app_id").name.agg(list)
    users = []
    for _, g in plays.sort_values(["nickname", "last_played_at"]).groupby("nickname"):
        history = g.app_id.tolist()
        counts = pd.Series([n for a in history for n in genre_names.get(a, []) if n not in SKIP_GENRES])
        users.append(TestUser(history, counts.value_counts().index[:2].tolist()))
    return users


def split(
    ds: Dataset, users: int, seed: int = 0, ranker_users: int = 0
) -> tuple[Dataset, list[TestUser], list[TestUser]]:
    """Обучение векторов, тестовые игроки, игроки для обучения реранкера (пусто, если ranker_users=0)."""
    test = pick_users(ds, users, seed)
    ranker = pick_users(ds, ranker_users, seed + 1, exclude=test) if ranker_users else set()
    is_test, is_ranker = ds.plays.nickname.isin(test), ds.plays.nickname.isin(ranker)
    return (
        replace(ds, plays=ds.plays[~is_test & ~is_ranker]),
        make_users(ds.plays[is_test], ds.genres),
        make_users(ds.plays[is_ranker], ds.genres),
    )


def review_users(
    reviews: pd.DataFrame, n: int = 5000, seed: int = 0, exclude: set[str] = frozenset()
) -> list[ReviewUser]:
    """Авторы с MIN_REVIEWS+ отзывами, среди которых есть и 4–5★, и 1–2★; первая половина — контекст."""
    rng = np.random.default_rng(seed)
    reviews = reviews.sort_values(["author_id", "created_at"])
    stats = reviews.groupby("author_id").rating.agg(
        n="size", pos=lambda r: (r >= 4).sum(), neg=lambda r: (r <= 2).sum()
    )
    good = stats[(stats.n >= MIN_REVIEWS) & (stats.pos >= 2) & (stats.neg >= 2)].index
    good = np.array(sorted(set(good) - set(exclude)))
    chosen = set(rng.choice(good, size=min(n * 2, len(good)), replace=False).tolist())
    out = []
    for author, g in reviews[reviews.author_id.isin(chosen)].groupby("author_id"):
        half = len(g) // 2
        first, second = g.iloc[:half], g.iloc[half:]
        u = ReviewUser(
            liked=first.app_id[first.rating >= 4].tolist(),
            disliked=first.app_id[first.rating <= 2].tolist(),
            order=first.app_id.tolist(),
            pos=second.app_id[second.rating >= 4].tolist(),
            neg=second.app_id[second.rating <= 2].tolist(),
            author=str(author),
            second=list(zip(second.app_id.tolist(), second.rating.astype(int).tolist(), strict=True)),
        )
        if u.pos and u.neg:
            out.append(u)
        if len(out) >= n:
            break
    return out


def static_protocol(rec: Recommender, tests: list[TestUser], personal: bool) -> dict[str, float]:
    head = np.argsort(-rec.pop, kind="stable")[:HEAD]
    head_set = set(head.tolist())
    hr, ndcg, tail, covered = [], [], [], set()
    for u in tests:
        seeds = u.history[:SEEDS]
        targets = set(rec.rows(u.history[SEEDS:]))

        def score(exclude=(), seeds=seeds):
            if personal:
                return rec.personal_scores(liked=seeds, shown=seeds, exclude=exclude)
            s = rec.scores(personal=False)
            s[rec.rows(seeds)] = -np.inf
            s[list(exclude)] = -np.inf
            return s

        s = score()
        top = np.argpartition(-s, 10)[:10]
        top = top[np.argsort(-s[top])]
        hits = [i in targets for i in top]
        hr.append(any(hits))
        ideal = sum(1 / np.log2(j + 2) for j in range(min(len(targets), 10)))
        ndcg.append(sum(h / np.log2(j + 2) for j, h in enumerate(hits)) / ideal)
        covered.update(top.tolist())
        if targets - head_set:  # хвост: «голову» убираем из кандидатов и из ответов
            s = score(exclude=head)
            tail.append(bool((targets - head_set).intersection(np.argpartition(-s, 10)[:10].tolist())))
    return {
        "HR@10": np.mean(hr),
        "NDCG@10": np.mean(ndcg),
        "HR@10 в хвосте": np.mean(tail) if tail else float("nan"),  # на крошечном каталоге хвоста нет
        "игр в выдачах": len(covered),
    }


def _first_word(title: str) -> str:
    word = title.lower().split(maxsplit=1)[0].strip(':!.,«»"') if title.strip() else ""
    return word if len(word) >= 4 else ""  # «на», «в», «3d» серией не считаем


def session_protocol(rec: Recommender, tests: list[TestUser], personal: bool) -> dict[str, float]:
    hits = np.zeros((len(tests), CARDS))
    near_dup, same_word, same_dev, genres10 = [], [], [], []
    for n, u in enumerate(tests):
        history = set(u.history)
        liked, disliked, shown = [], [], []
        for step in range(CARDS):
            cards = rec.next(liked, disliked, u.genres, shown=shown, personal=personal)
            if not cards:
                break
            a = cards[0].app_id
            shown.append(a)
            hits[n, step] = a in history
            (liked if a in history else disliked).append(a)
        rows = rec.rows(shown)
        games = [rec.games[i] for i in rows]
        sims = (rec.vectors[rows[:-1]] * rec.vectors[rows[1:]]).sum(axis=1)
        near_dup.append((sims >= NEAR_DUP).mean())
        words = [_first_word(g["title"]) for g in games]
        same_word.append(np.mean([a == b != "" for a, b in zip(words, words[1:], strict=False)]))
        devs = [g["developer_id"] for g in games]
        same_dev.append(np.mean([a == b is not None for a, b in zip(devs, devs[1:], strict=False)]))
        genres10.append(len({x for g in games[:10] for x in g["genre_names"]}))
    out = {f"карточки {a + 1}–{b}": hits[:, a:b].sum(1).mean() for a, b in PHASES}
    out[f"всего из {CARDS}"] = hits.sum(1).mean()
    out["почти клон подряд, %"] = 100 * np.mean(near_dup)
    out["то же слово подряд, %"] = 100 * np.mean(same_word)
    out["тот же разработчик подряд, %"] = 100 * np.mean(same_dev)
    out["жанров в первых 10"] = np.mean(genres10)
    return out


def explicit_protocol(rec: Recommender, users: list[ReviewUser], method: str) -> dict[str, float]:
    """AUC: доля пар (игра на 4–5★, игра на 1–2★) из второй половины отзывов, где первая выше.

    method: popularity, formula или ranker. Реранкер оценивает любые игры, не только кандидатов.
    С SASRec у rec формула оценивает так же, как отбирает кандидатов: z(формула) + вес · z(SASRec).
    """
    aucs = []
    for u in users:
        pos, neg = np.array(rec.rows(u.pos)), np.array(rec.rows(u.neg))
        if not len(pos) or not len(neg):
            continue
        rows = np.concatenate([pos, neg])
        if method == "popularity":
            s = rec.pop[rows]
        else:
            ctx = Context(rec.rows(u.liked), rec.rows(u.disliked), [], rec.rows(u.order))
            if method == "ranker":
                s = rec.ranker_scores(ctx, rows)
            else:
                f = rank_scores(rec.vectors, rec.pop, ctx.liked, ctx.disliked)
                if rec.sequence is not None and ctx.liked:
                    f = _z(f) + rec.sequence_weight * _z(rec.sequence.scores(ctx.liked))
                s = f[rows]
        sp, sn = s[: len(pos), None], s[None, len(pos) :]
        aucs.append(((sp > sn) + 0.5 * (sp == sn)).mean())
    return {"AUC 4–5★ против 1–2★": float(np.mean(aucs)) if aucs else float("nan"), "авторов": len(aucs)}


def evaluate(
    ds: Dataset,
    users: int = 2000,
    session_users: int = 500,
    seed: int = 0,
    variants: dict[str, dict] | None = None,
    ranker: bool = False,
    ranker_users: int = 5000,
    reviews: pd.DataFrame | None = None,
    review_count: int = 5000,
    cache_dir: Path | None = None,
    sequence: Path | None = None,
    **build_kwargs,
) -> dict[str, pd.DataFrame]:
    """variants — дополнительные персональные выдачи с другими параметрами Recommender: {"имя": {"diversity": 0}}.
    ranker — обучить реранкер на отдельных ranker_users игроках и сравнить с формулой.
    reviews — отзывы из data.load_reviews для протокола explicit.
    cache_dir — где хранить обучающие данные реранкера: имитация занимает ~10 мин, повтор берёт готовое.
    build_kwargs уходят в build: text_embeddings, parts, meta_weight.
    """
    from . import rerank

    t0 = time.time()
    train, tests, ranker_tests = split(ds, users, seed, ranker_users if ranker else 0)
    rec = build(train, **build_kwargs)
    log.info("модель на %d обучающих игроках за %.0f с, тестовых %d", rec.meta["players"], time.time() - t0, len(tests))
    rusers = review_users(reviews, review_count, seed) if reviews is not None else []

    seq_model = NumpySequence.load(sequence) if sequence else None
    rec.sequence = seq_model  # реранкер учится с признаками SASRec, если модель есть
    model: Ranker | None = None
    importance = pd.DataFrame()
    if ranker:
        # ключ — сами имена признаков, а не их число: однажды выборка с другими 26 признаками подошла
        # под имя «f26» и реранкер обучился на перепутанных колонках
        features_key = hashlib.sha1(",".join(rerank.FEATURES).encode()).hexdigest()[:10]
        name = f"ranker-data-seed{seed}-users{ranker_users}-{features_key}.npz"
        cache = cache_dir / name if cache_dir else None
        if cache and cache.exists():
            data = rerank.TrainingData.load(cache)
            log.info("обучающие данные реранкера из %s", cache)
        else:
            data = rerank.simulate(rec, ranker_tests, seed=seed)
            if cache:
                cache.parent.mkdir(parents=True, exist_ok=True)
                data.save(cache)
        model = rerank.train(data, seed=seed)
        importance = pd.DataFrame(model.importance(), columns=["признак", "доля важности"])
        log.info("реранкер обучен за %.0f с", time.time() - t0)

    runs = [
        ("базовая: популярность", False, None, "popularity", None),
        ("персональная: формула", True, None, "formula", None),
    ]
    if seq_model is not None:
        runs.append(("персональная: формула + SASRec", True, None, "formula", seq_model))
    if model is not None:
        runs.append(("персональная: реранкер", True, model, "ranker", seq_model))
    static, session, explicit = [], [], []
    for name, personal, ranker_model, method, seq in runs:
        rec.ranker, rec.sequence = ranker_model, seq
        static.append({"выдача": name, **static_protocol(rec, tests, personal)})
        session.append({"выдача": name, **session_protocol(rec, tests[:session_users], personal)})
        if rusers:
            explicit.append({"выдача": name, **explicit_protocol(rec, rusers, method)})
        log.info("%s за %.0f с", name, time.time() - t0)

    params = (
        "diversity",
        "recent",
        "developer_penalty",
        "rotate_genres",
        "ranker",
        "ranker_diversity",
        "ranker_developer_penalty",
        "quality_weight",
        "quality_floor",
    )
    defaults = {p: getattr(rec, p) for p in params}
    defaults["ranker"] = model
    rec.sequence = seq_model
    for name, overrides in (variants or {}).items():
        for p, v in {**defaults, **overrides}.items():
            setattr(rec, p, v)
        session.append({"выдача": name, **session_protocol(rec, tests[:session_users], True)})
        if rusers:
            method = "ranker" if rec.ranker is not None else "formula"
            explicit.append({"выдача": name, **explicit_protocol(rec, rusers, method)})
        log.info("%s за %.0f с", name, time.time() - t0)
    tables = {"static": pd.DataFrame(static), "session": pd.DataFrame(session)}
    if explicit:
        tables["explicit"] = pd.DataFrame(explicit)
    if len(importance):
        tables["importance"] = importance
    return tables
