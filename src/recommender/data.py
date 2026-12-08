"""Чтение CSV скрапера (scraper/README.md, раздел «Схема»)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DEFAULT_EXPORT = Path("data/export")

# Жанры каталога, которые не про вкус: служебные подборки и то, что не предлагаем на онбординге.
SERVICE_GENRES = {"editors_choice", "new", "for_babies", "casino"}
# Подборки каталога, а не жанры: на карточке не показываем.
COLLECTIONS = {"editors_choice", "new"}

GAME_COLUMNS = [
    "app_id", "title", "description", "developer_id", "rating", "rating_count", "age_rating",
    "cover_url", "play_url", "in_catalog", "first_published",
    "score_1", "score_2", "score_3", "score_4", "score_5",
]  # fmt: skip


@dataclass
class Dataset:
    games: pd.DataFrame  # каталог для выдачи, порядок строк = порядок векторов
    genres: pd.DataFrame  # app_id, name, title
    tags: pd.DataFrame  # app_id, tag_id, games_count
    plays: pd.DataFrame  # nickname, app_id, last_played_at
    gender: pd.Series = field(default_factory=lambda: pd.Series(dtype=str))  # nickname → m/f, только известные


def load(export_dir: Path = DEFAULT_EXPORT) -> Dataset:
    games = pd.read_csv(export_dir / "games.csv", usecols=lambda c: c in GAME_COLUMNS)
    # 18+ в выдачу не берём: в историях игроков их нет совсем, без авторизации их не видно
    games = games[(games.in_catalog == 1) & (games.age_rating != "18+")]
    games = games.drop(columns="in_catalog").sort_values("app_id").reset_index(drop=True)
    keep = set(games.app_id)

    categories = pd.read_csv(export_dir / "categories.csv")
    genres = pd.read_csv(export_dir / "game_categories.csv").merge(categories, on="category_id")
    tags = pd.read_csv(export_dir / "game_tags.csv").merge(
        pd.read_csv(export_dir / "tags.csv", usecols=["tag_id", "games_count"]), on="tag_id"
    )
    plays = pd.read_csv(export_dir / "player_games.csv", parse_dates=["last_played_at"])
    gender = pd.Series(dtype=str)
    if (export_dir / "player_gender.csv").exists():  # scraper: python -m yagames.gender
        g = pd.read_csv(export_dir / "player_gender.csv", dtype=str).dropna()
        gender = g[g.gender.isin(["m", "f"])].set_index("nickname").gender
    return Dataset(
        games=games,
        genres=genres[genres.app_id.isin(keep)][["app_id", "name", "title"]].reset_index(drop=True),
        tags=tags[tags.app_id.isin(keep)][["app_id", "tag_id", "games_count"]].reset_index(drop=True),
        plays=plays[plays.app_id.isin(keep)].reset_index(drop=True),
        gender=gender,
    )


def load_reviews(export_dir: Path = DEFAULT_EXPORT, games: pd.DataFrame | None = None) -> pd.DataFrame:
    """Отзывы из Яндекс Отзывов с оценкой 1–5: author_id, app_id, rating, created_at. Без анонимных."""
    reviews = pd.read_csv(
        export_dir / "ugc_reviews.csv",
        usecols=["author_id", "app_id", "rating", "created_at"],
        dtype={"author_id": str},
    )
    reviews = reviews.dropna(subset=["author_id", "rating"])
    if games is not None:
        reviews = reviews[reviews.app_id.isin(games.app_id)]
    return reviews.reset_index(drop=True)
