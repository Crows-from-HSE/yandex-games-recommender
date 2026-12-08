"""Офлайн-оценка персональной выдачи против базовой через тот же Recommender, что работает в сервисе.

Протоколы (подробно — docs/dataset.md):
  static  — первые SEEDS игр истории игрока считаем «интересно», ранжируем каталог и проверяем,
            попали ли наверх игры, сыгранные потом.
  session — онбординг по двум любимым жанрам игрока, затем CARDS карточек по одной: «интересно»,
            если игра есть в истории, иначе «неинтересно». Оценка пессимистичная, но методы сравнимы.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from .build import build
from .data import Dataset
from .model import Recommender

log = logging.getLogger(__name__)

SEEDS = 10
CARDS = 60
MIN_HISTORY = 20
HEAD = 200  # «голова» популярности для метрики по хвосту
SKIP_GENRES = {"casual"}  # «Казуальные» у половины каталога, на онбординге о вкусе почти ничего не говорят
PHASES = ((0, 10), (10, 30), (30, CARDS))
NEAR_DUP = 0.7  # сходство «почти клон»: дрифты на BMW между собой 0,72–0,86


@dataclass
class TestUser:
    history: list[int]  # app_id по времени
    genres: list[str]  # что игрок выбрал бы на онбординге


def split(ds: Dataset, users: int, seed: int = 0) -> tuple[Dataset, list[TestUser]]:
    rng = np.random.default_rng(seed)
    lengths = ds.plays.groupby("nickname").size()
    eligible = lengths[lengths >= MIN_HISTORY].index.to_numpy()
    test_names = set(rng.choice(eligible, size=min(users, len(eligible)), replace=False))
    is_test = ds.plays.nickname.isin(test_names)
    genre_names = ds.genres.groupby("app_id").name.agg(list)

    tests = []
    for _, g in ds.plays[is_test].sort_values(["nickname", "last_played_at"]).groupby("nickname"):
        history = g.app_id.tolist()
        counts = pd.Series([n for a in history for n in genre_names.get(a, []) if n not in SKIP_GENRES])
        tests.append(TestUser(history, counts.value_counts().index[:2].tolist()))
    return replace(ds, plays=ds.plays[~is_test]), tests


def static_protocol(rec: Recommender, tests: list[TestUser], personal: bool) -> dict[str, float]:
    head = set(np.argsort(-rec.pop, kind="stable")[:HEAD].tolist())
    hr, ndcg, tail, covered = [], [], [], set()
    for u in tests:
        seeds = rec.rows(u.history[:SEEDS])
        targets = set(rec.rows(u.history[SEEDS:]))
        s = rec.scores(liked=u.history[:SEEDS], personal=personal)
        s[seeds] = -np.inf
        top = np.argpartition(-s, 10)[:10]
        top = top[np.argsort(-s[top])]
        hits = [i in targets for i in top]
        hr.append(any(hits))
        ideal = sum(1 / np.log2(j + 2) for j in range(min(len(targets), 10)))
        ndcg.append(sum(h / np.log2(j + 2) for j, h in enumerate(hits)) / ideal)
        covered.update(top.tolist())
        if targets - head:  # хвост: «голову» убираем из выдачи и из ответов
            s[list(head)] = -np.inf
            tail.append(bool((targets - head).intersection(np.argpartition(-s, 10)[:10].tolist())))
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


def evaluate(
    ds: Dataset,
    users: int = 2000,
    session_users: int = 500,
    seed: int = 0,
    variants: dict[str, dict] | None = None,
    **build_kwargs,
) -> dict[str, pd.DataFrame]:
    """variants — дополнительные персональные выдачи с другими параметрами Recommender: {"имя": {"diversity": 0}}.
    build_kwargs уходят в build: text_embeddings, parts, meta_weight.
    """
    t0 = time.time()
    train, tests = split(ds, users, seed)
    rec = build(train, **build_kwargs)
    log.info("модель на %d обучающих игроках за %.0f с, тестовых %d", rec.meta["players"], time.time() - t0, len(tests))
    static, session = [], []
    for name, personal in (("базовая: популярность", False), ("персональная", True)):
        static.append({"выдача": name, **static_protocol(rec, tests, personal)})
        session.append({"выдача": name, **session_protocol(rec, tests[:session_users], personal)})
        log.info("%s за %.0f с", name, time.time() - t0)
    defaults = {p: getattr(rec, p) for p in ("diversity", "recent", "developer_penalty", "rotate_genres")}
    for name, params in (variants or {}).items():
        for p, v in {**defaults, **params}.items():
            setattr(rec, p, v)
        session.append({"выдача": name, **session_protocol(rec, tests[:session_users], True)})
        log.info("%s за %.0f с", name, time.time() - t0)
    return {"static": pd.DataFrame(static), "session": pd.DataFrame(session)}
