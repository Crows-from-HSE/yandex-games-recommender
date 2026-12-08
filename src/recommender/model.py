"""Онлайн-часть: по ответам игрока выбрать следующие игры. Нужен только numpy и артефакты из build.

Ранжирование (подобрано в docs/dataset.md):
    профиль = старт по выбранным жанрам + среднее «интересно» − NEG_WEIGHT · среднее «неинтересно»
    score   = ⟨вектор игры, профиль⟩ + POP_WEIGHT · log-популярность
Базовая выдача — популярность; если выбраны жанры, сначала популярное в них.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

POP_WEIGHT = 1.0
NEG_WEIGHT = 1.0
SEED_GAMES = 50  # стартовый профиль по жанрам = среднее этих самых популярных игр выбранных жанров
GENRE_BOOST = 10.0  # базовая выдача с жанрами: сначала все игры выбранных жанров по популярности
ARTIFACT_VERSION = 1
# «Похожа на X» показываем, только если сходство выше случайного: у случайных пар 99-й перцентиль ≈ 0,42,
# у десятого ближайшего соседа 10-й перцентиль ≈ 0,46 (артефакты 2026-12-08).
EXPLAIN_MIN_SIM = 0.4
# Разнообразие (#8): из кандидатов вычитается DIVERSITY · max(0, сходство с последними RECENT показанными)
# и DEVELOPER_PENALTY, если разработчик тот же, что у предыдущей карточки. До первого «интересно»
# карточки идут по очереди из выбранных жанров (ROTATE_GENRES). Подобрано на имитации сессии.
DIVERSITY = 0.3
RECENT = 5
DEVELOPER_PENALTY = 0.3
ROTATE_GENRES = True
CANDIDATES = 300  # разнообразие пересчитываем только среди лучших по скору


@dataclass(frozen=True)
class Card:
    app_id: int
    title: str
    description: str
    genres: list[str]  # человекочитаемые названия жанров
    image: str | None
    play_url: str
    score: float
    because: int | None = None  # app_id игры из «интересно», на которую карточка похожа больше всего
    because_title: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def rank_scores(
    vectors: np.ndarray,
    pop: np.ndarray,
    liked: list[int],
    disliked: list[int],
    seed: np.ndarray | None = None,
    pop_weight: float = POP_WEIGHT,
    neg_weight: float = NEG_WEIGHT,
) -> np.ndarray:
    """Скор каждой игры по строкам «интересно» и «неинтересно». Общая функция для сервиса и офлайн-оценки."""
    profile = np.zeros(vectors.shape[1], dtype=np.float32) if seed is None else seed.astype(np.float32, copy=True)
    if liked:
        profile += vectors[liked].mean(axis=0)
    if disliked:
        profile -= neg_weight * vectors[disliked].mean(axis=0)
    return vectors @ profile + pop_weight * pop


class Recommender:
    def __init__(self, games: list[dict], vectors: np.ndarray, pop: np.ndarray, genres: list[dict], meta: dict):
        if not (len(games) == len(vectors) == len(pop)):
            raise ValueError("games, vectors и popularity разной длины")
        self.games = games
        self.vectors = vectors.astype(np.float32, copy=False)
        self.pop = pop.astype(np.float32, copy=False)
        self.genres = genres  # [{name, title, games}] для онбординга, по убыванию числа игр
        self.meta = meta
        self.diversity = DIVERSITY
        self.recent = RECENT
        self.developer_penalty = DEVELOPER_PENALTY
        self.rotate_genres = ROTATE_GENRES
        self.row = {g["app_id"]: i for i, g in enumerate(games)}
        self._genre_title = {g["name"]: g["title"] for g in genres}
        names = sorted({n for g in games for n in g["genre_names"]})
        self._genre_rows = {
            n: np.array([i for i, g in enumerate(games) if n in g["genre_names"]], dtype=np.int64) for n in names
        }

    # --- артефакты -------------------------------------------------------------------------------------------

    def save(self, out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "games.json").write_text(json.dumps(self.games, ensure_ascii=False), encoding="utf-8")
        np.save(out / "vectors.npy", self.vectors)
        np.save(out / "popularity.npy", self.pop)
        meta = {**self.meta, "version": ARTIFACT_VERSION, "genres": self.genres}
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | str = "artifacts") -> Recommender:
        path = Path(path)
        meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
        if meta.get("version") != ARTIFACT_VERSION:
            raise ValueError(f"артефакты версии {meta.get('version')}, нужна {ARTIFACT_VERSION}: пересоберите build")
        games = json.loads((path / "games.json").read_text(encoding="utf-8"))
        genres = meta.pop("genres")
        return cls(games, np.load(path / "vectors.npy"), np.load(path / "popularity.npy"), genres, meta)

    # --- выдача ----------------------------------------------------------------------------------------------

    def onboarding_genres(self) -> list[dict]:
        """Жанры для первого экрана: [{name, title, games}]."""
        return self.genres

    def rows(self, app_ids: Iterable[int]) -> list[int]:
        """Строки известных игр; незнакомые app_id (сняли с каталога, 18+) пропускаются."""
        return [self.row[a] for a in app_ids if a in self.row]

    def genre_rows(self, genres: Iterable[str]) -> np.ndarray:
        parts = [self._genre_rows[g] for g in genres if g in self._genre_rows]
        return np.unique(np.concatenate(parts)) if parts else np.empty(0, dtype=np.int64)

    def genre_seed(self, genres: Iterable[str]) -> np.ndarray | None:
        rows = self.genre_rows(genres)
        if not len(rows):
            return None
        top = rows[np.argsort(-self.pop[rows], kind="stable")[:SEED_GAMES]]
        return self.vectors[top].mean(axis=0)

    def scores(
        self,
        liked: Iterable[int] = (),
        disliked: Iterable[int] = (),
        genres: Iterable[str] = (),
        personal: bool = True,
    ) -> np.ndarray:
        genres = list(genres)
        if not personal:
            s = self.pop.copy()
            s[self.genre_rows(genres)] += GENRE_BOOST
            return s
        return rank_scores(self.vectors, self.pop, self.rows(liked), self.rows(disliked), self.genre_seed(genres))

    def next(
        self,
        liked: Iterable[int] = (),
        disliked: Iterable[int] = (),
        genres: Iterable[str] = (),
        shown: Iterable[int] = (),
        k: int = 1,
        personal: bool = True,
    ) -> list[Card]:
        """Следующие k игр. shown — всё, что игрок уже видел, в порядке показа, включая отмеченные.

        Показанные не повторяются. Персональная выдача разнообразится по последним показанным карточкам,
        поэтому порядок shown важен. personal=False — базовая выдача тем же интерфейсом, для сравнения на демо.
        """
        liked, disliked, genres, shown = list(liked), list(disliked), list(genres), list(shown)
        s = self.scores(liked, disliked, genres, personal)
        seen = self.rows([*shown, *liked, *disliked])
        if personal and self.rotate_genres and len(genres) > 1 and not self.rows(liked):
            # до первого «интересно» — по очереди из каждого выбранного жанра
            s[self.genre_rows([genres[len(set(seen)) % len(genres)]])] += GENRE_BOOST
        s[seen] = -np.inf
        k = min(k, len(s) - len(set(seen)))
        if k <= 0:
            return []
        if personal and (self.diversity or self.developer_penalty):
            top, s = self._diversify(s, self.rows(shown)[-self.recent :] if self.recent else [], k)
        else:
            top = np.argpartition(-s, k - 1)[:k]
            top = top[np.argsort(-s[top], kind="stable")]
        liked_rows = self.rows(liked) if personal else []
        return [self._card(int(i), float(s[i]), liked_rows) for i in top]

    def _diversify(self, s: np.ndarray, recent: list[int], k: int) -> tuple[list[int], np.ndarray]:
        """Жадный MMR: каждая следующая карточка — лучшая по скору за вычетом похожести на недавние."""
        m = min(len(s), max(CANDIDATES, k))
        cand = np.argpartition(-s, m - 1)[:m]
        cand = cand[np.isfinite(s[cand])]
        base = s[cand].copy()
        dev = np.array([self.games[i]["developer_id"] for i in cand], dtype=object)
        picked: list[int] = []
        adjusted = s.copy()
        for _ in range(min(k, len(cand))):
            context = [*recent, *picked]
            pen = np.zeros(len(cand))
            if context and self.diversity:
                pen += self.diversity * np.clip(self.vectors[cand] @ self.vectors[context].T, 0, None).max(axis=1)
            if context and self.developer_penalty:
                last_dev = self.games[context[-1]]["developer_id"]
                pen += self.developer_penalty * ((dev == last_dev) & (last_dev is not None))
            score = base - pen
            score[np.isin(cand, picked)] = -np.inf
            j = int(np.argmax(score))
            picked.append(int(cand[j]))
            adjusted[cand[j]] = score[j]
        return picked, adjusted

    def _card(self, i: int, score: float, liked_rows: list[int]) -> Card:
        g = self.games[i]
        because = None
        if liked_rows:
            sims = self.vectors[liked_rows] @ self.vectors[i]
            if sims.max() >= EXPLAIN_MIN_SIM:
                because = self.games[liked_rows[int(np.argmax(sims))]]
        return Card(
            app_id=g["app_id"],
            title=g["title"],
            description=g["description"],
            genres=[self._genre_title.get(n, n) for n in g["genre_names"]],
            image=g["image"],
            play_url=g["play_url"],
            score=score,
            because=because["app_id"] if because else None,
            because_title=because["title"] if because else None,
        )
