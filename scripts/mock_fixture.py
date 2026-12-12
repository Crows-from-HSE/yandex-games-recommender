"""Данные мок-API фронтенда из артефактов модели: frontend/src/api/mock/fixture.json.

Пока нет бэкенда (#36), фронтенд отвечает сам себе по контракту docs/openapi.yaml, но на
настоящих играх. Здесь из артефактов берутся:
- игры (обложки, жанры, описания);
- карта игр — PCA векторов модели до трёх чисел (3D-карта, #57);
- соседи каждой игры — косинус гибридных векторов.

Запуск: uv run python scripts/mock_fixture.py [artifacts]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ONBOARDING_GENRES = 16  # жанров на первом экране
GAMES_PER_GENRE = 18  # самых популярных игр каждого жанра в мок-каталоге
MAP_SAMPLE = 4000  # точек на карте, кроме игр каталога
NEIGHBOURS = 6
MIN_SIMILARITY = 0.3
DESCRIPTION_CHARS = 280
OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "api" / "mock" / "fixture.json"


def main(artifacts: Path) -> None:
    games = json.loads((artifacts / "games.json").read_text(encoding="utf-8"))
    meta = json.loads((artifacts / "meta.json").read_text(encoding="utf-8"))
    vectors = np.load(artifacts / "vectors.npy").astype(np.float64)
    pop = np.load(artifacts / "popularity.npy")
    titles = {**meta.get("genre_titles", {}), **{g["name"]: g["title"] for g in meta["genres"]}}
    genres = meta["genres"][:ONBOARDING_GENRES]

    # карта: три главные компоненты, общий масштаб (форма облака сохраняется)
    centered = vectors - vectors.mean(axis=0)
    _, _, vt = np.linalg.svd(centered[np.random.default_rng(0).choice(len(vectors), 6000, replace=False)])
    xy = centered @ vt[:3].T
    xy /= np.abs(xy).max()

    order = np.argsort(-pop)
    chosen: list[int] = []
    for genre in genres:
        rows = [i for i in order if genre["name"] in games[i]["genre_names"]][:GAMES_PER_GENRE]
        chosen += [i for i in rows if i not in chosen]

    unit = vectors[chosen] / np.linalg.norm(vectors[chosen], axis=1, keepdims=True)
    similarity = unit @ unit.T
    np.fill_diagonal(similarity, -1)

    catalog = []
    for k, i in enumerate(chosen):
        g = games[i]
        near = [
            [games[chosen[j]]["app_id"], round(float(similarity[k, j]), 3)]
            for j in np.argsort(-similarity[k])[:NEIGHBOURS]
            if similarity[k, j] >= MIN_SIMILARITY
        ]
        description = " ".join((g.get("description") or "").split())
        if len(description) > DESCRIPTION_CHARS:
            description = description[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "…"
        catalog.append(
            {
                "app_id": g["app_id"],
                "title": g["title"],
                "description": description,
                "genres": [titles.get(n, n) for n in g["genre_names"]],
                "genre_names": g["genre_names"],
                "image": g.get("image"),
                "play_url": g["play_url"],
                "developer_id": g.get("developer_id"),
                "rating": g.get("rating") or None,
                "rating_count": g.get("rating_count") or 0,
                "popularity": round(float(pop[i]), 4),
                "x": round(float(xy[i, 0]), 4),
                "y": round(float(xy[i, 1]), 4),
                "z": round(float(xy[i, 2]), 4),
                "near": near,
            }
        )

    rest = np.setdiff1d(np.arange(len(games)), chosen)
    sample = np.random.default_rng(1).choice(rest, MAP_SAMPLE, replace=False)
    points = [
        [games[i]["app_id"], *(round(float(v), 3) for v in xy[i]), (games[i]["genre_names"] or [""])[0]]
        for i in sorted(sample)
    ]

    fixture = {
        "version": meta.get("built_at", "unknown"),
        "games_total": len(games),
        "genres": genres,
        "genre_titles": titles,
        "games": catalog,
        "map": points,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT}: {len(catalog)} игр, {len(points)} точек карты, {OUT.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "artifacts"))
