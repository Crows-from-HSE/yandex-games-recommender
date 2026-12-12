"""Сборка артефактов: из CSV скрапера — таблица игр, векторы, популярность, жанры для онбординга."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import features
from .data import SERVICE_GENRES, Dataset
from .embed import load_embeddings
from .model import Recommender

log = logging.getLogger(__name__)


PARTS = ("hybrid", "content", "cf")


def _date(value) -> str | None:
    """Дата публикации ГГГГ-ММ-ДД из строки скрапера «2018-11-15 16:21:27+03:00»."""
    return None if value is None or pd.isna(value) else str(value)[:10]


def _clean(value) -> str | None:
    return None if pd.isna(value) or value == "" else str(value)


def build(
    ds: Dataset,
    text_embeddings: Path | None = None,
    parts: str = "hybrid",
    meta_weight: float = features.META_WEIGHT,
) -> Recommender:
    """text_embeddings — папка из embed: текст описаний из модели вместо TF-IDF.
    parts — какие векторы в выдаче: гибрид (по умолчанию) или одна часть, для сравнения в evaluate.
    """
    if parts not in PARTS:
        raise ValueError(f"parts: одно из {PARTS}")
    t0 = time.time()
    games = ds.games
    content = cf = keywords = None
    if parts in ("hybrid", "content"):
        text_emb = load_embeddings(text_embeddings, games.app_id.to_numpy()) if text_embeddings else None
        content, keywords = features.content_vectors(
            games, ds.genres, ds.tags, text_emb=text_emb, meta_weight=meta_weight, with_keywords=True
        )
        log.info("content %s за %.0f с", content.shape, time.time() - t0)
    if parts in ("hybrid", "cf"):
        cf = features.cf_vectors(ds.plays, games)
        log.info("cf %s за %.0f с", cf.shape, time.time() - t0)
    chosen = {"hybrid": lambda: features.hybrid_vectors(content, cf), "content": lambda: content, "cf": lambda: cf}
    vectors = chosen[parts]().astype(np.float32)
    pop = features.popularity(ds.plays, games).astype(np.float32)
    female = features.female_share(ds.plays, games, ds.gender)

    genre_names = ds.genres.groupby("app_id").name.agg(list)
    records = [
        {
            "app_id": int(g.app_id),
            "title": str(g.title),
            "description": _clean(g.description) or "",
            "genre_names": genre_names.get(g.app_id, []),
            "image": _clean(g.cover_url),
            "play_url": _clean(g.play_url) or f"https://yandex.ru/games/app/{int(g.app_id)}",
            "developer_id": None if pd.isna(g.developer_id) else int(g.developer_id),
            "rating": None if pd.isna(g.rating) else float(g.rating),
            "rating_count": 0 if pd.isna(g.rating_count) else int(g.rating_count),
            "published": _date(getattr(g, "first_published", None)),
            "scores": [0 if pd.isna(v) else int(v) for v in (getattr(g, f"score_{i}", None) for i in range(1, 6))],
        }
        for g in games.itertuples(index=False)
    ]
    for rec_, share in zip(records, female, strict=True):
        rec_["female_share"] = None if np.isnan(share) else round(float(share), 4)
    counts = ds.genres.groupby(["name", "title"]).size().reset_index(name="games")
    onboarding = [
        {"name": r.name, "title": r.title, "games": int(r.games)}
        for r in counts.sort_values("games", ascending=False).itertuples(index=False)
        if r.name not in SERVICE_GENRES
    ]
    meta = {
        "built_at": datetime.now(UTC).date().isoformat(),
        "games": len(records),
        "players": int(ds.plays.nickname.nunique()),
        "parts": parts,
        "text": str(text_embeddings.name) if text_embeddings else "tfidf",
        "genre_titles": dict(ds.genres[["name", "title"]].drop_duplicates("name").itertuples(index=False)),
        "dims": {
            "content": 0 if content is None else int(content.shape[1]),
            "cf": 0 if cf is None else int(cf.shape[1]),
        },
    }
    rec = Recommender(records, vectors, pop, onboarding, meta)
    rec.keywords = keywords
    rec.map_mean, rec.map_components = features.map_basis(vectors)
    return rec


def ranker_players(ds: Dataset, ranker_users: int = 5000, seed: int = 0) -> set[str]:
    """Игроки для обучения реранкера — один и тот же отбор для векторов, SASRec и реранкера."""
    from .evaluate import pick_users

    return pick_users(ds, ranker_users, seed)


def build_with_ranker(
    ds: Dataset, ranker_users: int = 5000, seed: int = 0, sequence=None, **build_kwargs
) -> Recommender:
    """Векторы — на всех игроках, кроме ranker_users; на них имитируем сессии, берём группы по истории
    и учим реранкер.

    Игроки реранкера не должны попасть в обучение векторов и SASRec: иначе их сходства «подсмотрены».
    sequence — NumpySequence, обученный командой `recommender sequence` на тех же игроках (отдельным
    процессом: torch и LightGBM в одном процессе на macOS зависают).
    """
    from . import rerank
    from .evaluate import make_users

    names = ranker_players(ds, ranker_users, seed)
    is_ranker = ds.plays.nickname.isin(names)
    rec = build(replace(ds, plays=ds.plays[~is_ranker]), **build_kwargs)
    if sequence is not None:
        if sequence.out.shape[1] != len(rec.games):
            raise ValueError("SASRec обучен на другом каталоге: пересоберите `recommender sequence`")
        rec.sequence = sequence
    data = rerank.training_data(rec, make_users(ds.plays[is_ranker], ds.genres), seed=seed)
    rec.ranker = rerank.train(data, seed=seed)
    rec.meta["ranker"] = {"players": len(names), "groups": len(data.group), "rows": len(data.y)}
    return rec
