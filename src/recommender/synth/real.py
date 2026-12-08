"""Мир из реальных данных: каталог, векторы, качество, популярность и истории реальных игроков."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..build import build
from ..data import DEFAULT_EXPORT, load
from ..evaluate import MIN_HISTORY
from ..evaluate import make_users as real_users
from .world import Users, World, WorldParams, calibrate_shifts, make_users, make_world


def from_real(
    export_dir: Path = DEFAULT_EXPORT, params: WorldParams | None = None, seed: int = 0
) -> tuple[World, Users]:
    """Мир и синтетические игроки — по одному на каждого реального игрока с историей от MIN_HISTORY игр."""
    ds = load(export_dir)
    rec = build(ds)
    app_ids = np.array([g["app_id"] for g in rec.games])
    world = make_world(
        rec.vectors, rec.quality_z, rec.pop, app_ids, [g["genre_names"] for g in rec.games], params, seed
    )
    people = [u for u in real_users(ds.plays, ds.genres) if len(u.history) >= MIN_HISTORY]
    histories = [np.array(rec.rows(u.history)) for u in people]
    users = make_users(world, histories, [u.genres for u in people], seed)
    calibrate_shifts(world, users)
    return world, users
