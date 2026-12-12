"""Артефакты модели (#44) уходят в публичный релиз: в них только каталог игр и веса, без ников и историй."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from recommender.build import build_with_ranker
from recommender.data import load

from .conftest import _write

ALLOWED_GAME_FIELDS = {
    "app_id",
    "title",
    "description",
    "genre_names",
    "image",
    "play_url",
    "developer_id",
    "rating",
    "rating_count",
    "published",
    "scores",
    "female_share",
}


def test_artifacts_have_no_players(tmp_path: Path):
    export = tmp_path / "export"
    export.mkdir()
    _write(export)
    plays = pd.read_csv(export / "player_games.csv")
    nicks = {n: f"secretnick{i:04d}" for i, n in enumerate(plays.nickname.unique())}
    plays.assign(nickname=plays.nickname.map(nicks)).to_csv(export / "player_games.csv", index=False)

    rec = build_with_ranker(load(export), ranker_users=30)
    out = tmp_path / "artifacts"
    rec.save(out)

    secrets = set(nicks.values())
    for file in sorted(out.iterdir()):
        if file.suffix in (".json", ".txt"):
            text = file.read_text(encoding="utf-8")
            assert not any(s in text for s in secrets), f"ник игрока в {file.name}"
        elif file.suffix in (".npy", ".npz"):
            arrays = [np.load(file)] if file.suffix == ".npy" else list(np.load(file).values())
            for a in arrays:
                assert a.dtype.kind in "fiub" or not any(s in str(v) for v in a.ravel() for s in secrets), file.name
        else:
            raise AssertionError(f"неизвестный файл в артефактах: {file.name}")

    games = json.loads((out / "games.json").read_text(encoding="utf-8"))
    assert set().union(*(g.keys() for g in games)) <= ALLOWED_GAME_FIELDS
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert isinstance(meta["players"], int)  # только число игроков, без списков
