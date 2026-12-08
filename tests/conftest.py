"""Синтетический каталог в формате CSV скрапера: два кластера игр (гонки и головоломки) и их игроки."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from recommender.build import build
from recommender.data import load

PER_CLUSTER = 30
RACE_IDS = list(range(1000, 1000 + PER_CLUSTER))
PUZZLE_IDS = list(range(2000, 2000 + PER_CLUSTER))
ADULT_ID = 3000
HIDDEN_ID = 3001

RACE_WORDS = ["гонки", "машины", "трасса", "скорость", "дрифт", "автомобиль"]
PUZZLE_WORDS = ["головоломка", "пазлы", "логика", "уровни", "собери", "думай"]


def _write(path: Path) -> None:
    rng = np.random.default_rng(0)
    games = []
    for ids, words, genre in ((RACE_IDS, RACE_WORDS, "race"), (PUZZLE_IDS, PUZZLE_WORDS, "puzzles")):
        for n, app_id in enumerate(ids):
            text = " ".join(rng.choice(words, size=12))
            games.append((app_id, f"{genre} {n}", text, genre))
    rows = [
        {
            "app_id": a, "slug": f"g-{a}", "title": t, "developer_id": a % 7, "developer_name": "dev",
            "rating": 4.0, "rating_count": 10, "gq_rating": None, "age_rating": "6+",
            "cover_url": f"https://img/{a}", "icon_url": None, "play_url": f"https://yandex.ru/games/app/{a}",
            "description": d, "instruction": "", "seo_description": "", "game_url": "", "in_catalog": 1,
        }
        for a, t, d, _ in games
    ]  # fmt: skip
    rows.append({**rows[0], "app_id": ADULT_ID, "title": "adult", "age_rating": "18+"})
    rows.append({**rows[0], "app_id": HIDDEN_ID, "title": "hidden", "in_catalog": 0})
    pd.DataFrame(rows).to_csv(path / "games.csv", index=False)

    pd.DataFrame(
        [
            {"category_id": 1, "name": "race", "title": "Гоночные игры"},
            {"category_id": 2, "name": "puzzles", "title": "Головоломки"},
            {"category_id": 3, "name": "casual", "title": "Казуальные"},
            {"category_id": 4, "name": "new", "title": "Новые"},
        ]
    ).to_csv(path / "categories.csv", index=False)
    cat = {"race": 1, "puzzles": 2}
    gc = [{"app_id": a, "category_id": cat[g]} for a, _, _, g in games]
    gc += [{"app_id": a, "category_id": 3} for a, _, _, _ in games[::3]]  # «Казуальные» у трети
    gc.append({"app_id": RACE_IDS[0], "category_id": 4})
    pd.DataFrame(gc).to_csv(path / "game_categories.csv", index=False)

    pd.DataFrame(
        [{"tag_id": 1, "title": "бесплатные", "slug": "free", "games_count": 999}]
        + [{"tag_id": 2, "title": "автомобили", "slug": "cars", "games_count": PER_CLUSTER}]
    ).to_csv(path / "tags.csv", index=False)
    gt = [{"app_id": a, "tag_id": 1} for a, _, _, _ in games] + [{"app_id": a, "tag_id": 2} for a in RACE_IDS]
    pd.DataFrame(gt).to_csv(path / "game_tags.csv", index=False)

    # популярность внутри кластера убывает с номером игры; каждый игрок играет в 20–25 игр своего кластера
    plays = []
    for cluster, ids in (("r", RACE_IDS), ("p", PUZZLE_IDS)):
        weights = 1 / np.arange(1, PER_CLUSTER + 1)
        for u in range(60):
            k = int(rng.integers(20, 26))
            chosen = rng.choice(ids, size=k, replace=False, p=weights / weights.sum())
            for t, a in enumerate(chosen):
                plays.append({"nickname": f"{cluster}{u}", "app_id": int(a), "last_played_at": f"2026-11-{t + 1:02d}"})
    pd.DataFrame(plays).to_csv(path / "player_games.csv", index=False)


@pytest.fixture(scope="session")
def export_dir(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("export")
    _write(path)
    return path


@pytest.fixture(scope="session")
def dataset(export_dir):
    return load(export_dir)


@pytest.fixture(scope="session")
def rec(dataset):
    return build(dataset)
