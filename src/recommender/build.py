"""Сборка артефактов: из CSV скрапера — таблица игр, векторы, популярность, жанры для онбординга."""

from __future__ import annotations

import logging
import time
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
    content = cf = None
    if parts in ("hybrid", "content"):
        text_emb = load_embeddings(text_embeddings, games.app_id.to_numpy()) if text_embeddings else None
        content = features.content_vectors(games, ds.genres, ds.tags, text_emb=text_emb, meta_weight=meta_weight)
        log.info("content %s за %.0f с", content.shape, time.time() - t0)
    if parts in ("hybrid", "cf"):
        cf = features.cf_vectors(ds.plays, games)
        log.info("cf %s за %.0f с", cf.shape, time.time() - t0)
    chosen = {"hybrid": lambda: features.hybrid_vectors(content, cf), "content": lambda: content, "cf": lambda: cf}
    vectors = chosen[parts]().astype(np.float32)
    pop = features.popularity(ds.plays, games).astype(np.float32)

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
        }
        for g in games.itertuples(index=False)
    ]
    counts = ds.genres.groupby(["name", "title"]).size().reset_index(name="games")
    onboarding = [
        {"name": r.name, "title": r.title, "games": int(r.games)}
        for r in counts.sort_values("games", ascending=False).itertuples(index=False)
        if r.name not in SERVICE_GENRES
    ]
    meta = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "games": len(records),
        "players": int(ds.plays.nickname.nunique()),
        "parts": parts,
        "text": str(text_embeddings.name) if text_embeddings else "tfidf",
        "dims": {
            "content": 0 if content is None else int(content.shape[1]),
            "cf": 0 if cf is None else int(cf.shape[1]),
        },
    }
    return Recommender(records, vectors, pop, onboarding, meta)
