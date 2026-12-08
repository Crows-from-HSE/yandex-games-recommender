"""Сборка артефактов: из CSV скрапера — таблица игр, векторы, популярность, жанры для онбординга."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from . import features
from .data import SERVICE_GENRES, Dataset
from .model import Recommender

log = logging.getLogger(__name__)


def _clean(value) -> str | None:
    return None if pd.isna(value) or value == "" else str(value)


def build(ds: Dataset) -> Recommender:
    t0 = time.time()
    games = ds.games
    content = features.content_vectors(games, ds.genres, ds.tags)
    log.info("content %s за %.0f с", content.shape, time.time() - t0)
    cf = features.cf_vectors(ds.plays, games)
    log.info("cf %s за %.0f с", cf.shape, time.time() - t0)
    vectors = features.hybrid_vectors(content, cf).astype(np.float32)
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
        "dims": {"content": int(content.shape[1]), "cf": int(cf.shape[1])},
    }
    return Recommender(records, vectors, pop, onboarding, meta)
