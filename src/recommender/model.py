"""Онлайн-часть: по ответам игрока выбрать следующие игры. Нужен только numpy и артефакты из build.

Ранжирование (подобрано в docs/dataset.md):
    профиль = старт по выбранным жанрам + среднее «интересно» − NEG_WEIGHT · среднее «неинтересно»
    score   = ⟨вектор игры, профиль⟩ + POP_WEIGHT · log-популярность
Базовая выдача — популярность; если выбраны жанры, сначала популярное в них.
Если в артефактах есть реранкер (rerank.py, #12), формула только отбирает CANDIDATES кандидатов,
а порядок между ними решает обученная модель.
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .data import COLLECTIONS
from .features import MAP_DIMS, Keywords, map_basis
from .rerank import Context, Ranker, features
from .sequence import NumpySequence

POP_WEIGHT = 1.0
NEG_WEIGHT = 1.0
SEED_GAMES = 50  # стартовый профиль по жанрам = среднее этих самых популярных игр выбранных жанров
GENRE_BOOST = 10.0  # базовая выдача с жанрами: сначала все игры выбранных жанров по популярности
ARTIFACT_VERSION = 6  # 6: карта игр и словарь «слов вкуса» для панели (#43)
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
CANDIDATES = 300  # разнообразие и реранкер работают только среди лучших по формуле
# Скоры реранкера стандартизуются среди кандидатов, и у лучших отрыв в несколько σ: штрафы разнообразия
# для него свои и крупнее (подбор в docs/dataset.md).
RANKER_DIVERSITY = 1.5
RANKER_DEVELOPER_PENALTY = 1.0
# Реранкер учится на «сыграл», а понравится ли игра, лучше всего предсказывает её качество
# (AUC 0,70 на отзывах против 0,54 у сходства по векторам, docs/dataset.md). К скору реранкера
# прибавляется QUALITY_WEIGHT · стандартизованное байесовское среднее оценок игры: у игр с 10–30 оценками
# оно не верит крайностям, а у игр со скрытым рейтингом (Яндекс показывает его только с 10 оценок, в данных
# там нули) равно априорному — сырой рейтинг там 0.
QUALITY_WEIGHT = 0.5
QUALITY_PRIOR = 4.0  # средняя оценка, к которой тянем игры с малым числом оценок
QUALITY_PRIOR_VOTES = 20  # сколько «виртуальных» оценок у априорного среднего
# «Отсев плохого»: игры из худших QUALITY_FLOOR по качеству опускаются вниз выдачи, порядок остальных
# решает реранкер. 0 — выключено.
QUALITY_FLOOR = 0.0
FLOOR_PENALTY = 10.0  # в единицах сырого скора реранкера (σ ≈ 0,8): ниже любого нормального кандидата


# #24: SASRec — «что играют после этого». Кандидаты отбираются по z(формула) + SEQUENCE_WEIGHT · z(SASRec):
# на статическом протоколе вес 2 дал HR@10 0,834 против 0,804 у одной формулы (docs/dataset.md).
SEQUENCE_WEIGHT = 2.0
SEQUENCE_FILE = "sasrec.npz"
# Выдачи со штрафом за однообразие по последним состояниям сессий: «место до последнего ответа» (#43) — это
# место в выдаче предыдущего шага, она уже посчитана. Хранятся только кандидаты (≤ CANDIDATES чисел).
SELECTION_CACHE = 1024
MAP_FILE = "map.npz"  # карта игр (#43): среднее и две главные компоненты векторов
KEYWORDS_FILE = "keywords.npz"  # словарь «слов вкуса» (#43)


def _z(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / (x.std() + 1e-12)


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


def profile_vector(
    vectors: np.ndarray,
    liked: list[int],
    disliked: list[int],
    seed: np.ndarray | None = None,
    neg_weight: float = NEG_WEIGHT,
) -> np.ndarray:
    """Профиль = старт по жанрам + среднее «интересно» − NEG_WEIGHT · среднее «неинтересно» (строки каталога)."""
    profile = np.zeros(vectors.shape[1], dtype=np.float32) if seed is None else seed.astype(np.float32, copy=True)
    if liked:
        profile += vectors[liked].mean(axis=0)
    if disliked:
        profile -= neg_weight * vectors[disliked].mean(axis=0)
    return profile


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
    return vectors @ profile_vector(vectors, liked, disliked, seed, neg_weight) + pop_weight * pop


@dataclass
class Choice:
    """Всё, что посчитано при выборе карточек: из этого же собирается объяснение (#43), без второго прохода."""

    rows: list[int]  # выбранные строки по порядку
    scores: np.ndarray  # скор каждой игры до штрафа за однообразие; −inf — не кандидат или показана
    adjusted: np.ndarray  # то же после штрафа за однообразие (у выбранных — итоговый скор)
    first: dict[int, float]  # скоры кандидатов на первом шаге MMR — «что ещё рассматривали»
    cand: np.ndarray | None = None  # кандидаты первого этапа по убыванию (персональная выдача)
    formula: np.ndarray | None = None
    ctx: Context | None = None
    boosted: np.ndarray | None = None  # скоры отбора кандидатов с ротацией жанров
    x: np.ndarray | None = None  # признаки реранкера по кандидатам
    ranker_raw: np.ndarray | None = None  # сырые скоры реранкера по кандидатам
    quality: np.ndarray | None = None  # поправка на качество по кандидатам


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
        self.ranker: Ranker | None = None
        self.sequence: NumpySequence | None = None  # SASRec (#24), без torch
        self.sequence_weight = SEQUENCE_WEIGHT
        self.ranker_diversity = RANKER_DIVERSITY
        self.ranker_developer_penalty = RANKER_DEVELOPER_PENALTY
        self.quality_weight = QUALITY_WEIGHT
        self.quality_floor = QUALITY_FLOOR
        self.keywords: Keywords | None = None  # «слова вкуса» (#43); None — текст из эмбеддингов или старая сборка
        self.map_mean: np.ndarray | None = None  # карта игр (#43)
        self.map_components: np.ndarray | None = None
        self._selection_cache: OrderedDict[tuple, tuple[np.ndarray, np.ndarray]] = OrderedDict()
        self._selection_lock = threading.Lock()
        self.row = {g["app_id"]: i for i, g in enumerate(games)}
        self._genre_title = {**meta.get("genre_titles", {}), **{g["name"]: g["title"] for g in genres}}
        names = sorted({n for g in games for n in g["genre_names"]})
        self._genre_rows = {
            n: np.array([i for i, g in enumerate(games) if n in g["genre_names"]], dtype=np.int64) for n in names
        }
        self._item_features(names)

    def _item_features(self, genre_names: list[str]) -> None:
        """Массивы по играм для реранкера: части векторов, жанры, разработчик, рейтинг, возраст."""
        dims = self.meta.get("dims", {})
        dc, dcf = dims.get("content", 0), dims.get("cf", 0)
        if dc and dcf and dc + dcf == self.vectors.shape[1]:  # гибрид: [content, cf] / √2
            self.content_part = self.vectors[:, :dc] * np.float32(np.sqrt(2))
            self.cf_part = self.vectors[:, dc:] * np.float32(np.sqrt(2))
        else:
            self.content_part = self.cf_part = self.vectors
        col = {n: j for j, n in enumerate(genre_names)}
        self.genre_onehot = np.zeros((len(self.games), len(genre_names)), dtype=np.float32)
        for i, g in enumerate(self.games):
            self.genre_onehot[i, [col[n] for n in g["genre_names"]]] = 1
        self.developer = np.array([g.get("developer_id") or -1 for g in self.games], dtype=np.int64)
        self.rating = np.array([np.nan if g.get("rating") is None else g["rating"] for g in self.games], np.float32)
        self.log_rating_count = np.log1p(np.array([g.get("rating_count") or 0 for g in self.games], np.float32))
        built = datetime.fromisoformat(self.meta["built_at"]) if "built_at" in self.meta else None
        self.age_days = np.array(
            [
                (built - datetime.fromisoformat(g["published"])).days if built and g.get("published") else np.nan
                for g in self.games
            ],
            dtype=np.float32,
        )
        self.has_cf = (np.linalg.norm(self.cf_part, axis=1) > 0.1).astype(np.float32)
        self.quality_z = self._quality_z()
        self.female_share = np.array(
            [np.nan if g.get("female_share") is None else g["female_share"] for g in self.games], dtype=np.float32
        )

    def _quality_z(self) -> np.ndarray:
        """Стандартизованное байесовское среднее по оценкам 1–5; без распределения оценок — по рейтингу."""
        scores = np.array([g.get("scores") or [0, 0, 0, 0, 0] for g in self.games], dtype=np.float64)
        votes = scores.sum(axis=1)
        if votes.sum() > 0:
            q = (scores @ np.arange(1, 6) + QUALITY_PRIOR * QUALITY_PRIOR_VOTES) / (votes + QUALITY_PRIOR_VOTES)
        else:  # старые данные без score_1..5
            q = np.where(np.isfinite(self.rating), self.rating, QUALITY_PRIOR)
        if q.std() == 0:
            return np.zeros(len(self.games), dtype=np.float32)
        return ((q - q.mean()) / q.std()).astype(np.float32)

    # --- артефакты -------------------------------------------------------------------------------------------

    def save(self, out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "games.json").write_text(json.dumps(self.games, ensure_ascii=False), encoding="utf-8")
        np.save(out / "vectors.npy", self.vectors)
        np.save(out / "popularity.npy", self.pop)
        meta = {**self.meta, "version": ARTIFACT_VERSION, "genres": self.genres}
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.ranker is not None:
            self.ranker.save(out)
        if self.sequence is not None:
            self.sequence.save(out / SEQUENCE_FILE)
        if self.map_components is not None:
            np.savez(out / MAP_FILE, mean=self.map_mean, components=self.map_components)
        if self.keywords is not None:
            np.savez_compressed(
                out / KEYWORDS_FILE, words=np.array(self.keywords.words), loadings=self.keywords.loadings
            )

    @classmethod
    def load(cls, path: Path | str = "artifacts") -> Recommender:
        path = Path(path)
        meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
        if meta.get("version") != ARTIFACT_VERSION:
            raise ValueError(f"артефакты версии {meta.get('version')}, нужна {ARTIFACT_VERSION}: пересоберите build")
        games = json.loads((path / "games.json").read_text(encoding="utf-8"))
        genres = meta.pop("genres")
        rec = cls(games, np.load(path / "vectors.npy"), np.load(path / "popularity.npy"), genres, meta)
        rec.ranker = Ranker.load(path)  # ranker.txt есть — реранкер включается сам
        if (path / SEQUENCE_FILE).exists():  # sasrec.npz есть — модель последовательности тоже
            rec.sequence = NumpySequence.load(path / SEQUENCE_FILE)
        if (path / MAP_FILE).exists():
            with np.load(path / MAP_FILE) as m:
                rec.map_mean, rec.map_components = m["mean"], m["components"]
        if rec.map_components is None or len(rec.map_components) < MAP_DIMS:
            # артефакты с плоской картой (до #57): та же PCA с тем же зерном, первые две оси совпадают
            rec.map_mean, rec.map_components = map_basis(rec.vectors)
        if (path / KEYWORDS_FILE).exists():
            with np.load(path / KEYWORDS_FILE) as k:
                rec.keywords = Keywords([str(w) for w in k["words"]], k["loadings"])
        return rec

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
        choice = self._choose(liked, disliked, genres, shown, k, personal)
        liked_rows = self.rows(liked) if personal else []
        return [self._card(i, float(choice.adjusted[i]), liked_rows) for i in choice.rows]

    def recommend(
        self,
        liked: Iterable[int] = (),
        disliked: Iterable[int] = (),
        genres: Iterable[str] = (),
        shown: Iterable[int] = (),
        personal: bool = True,
        compare_previous: bool = True,
    ) -> tuple[Card, dict] | None:
        """Следующая карточка вместе с объяснением выбора (#43) — тот же выбор, что у next(k=1).

        compare_previous — посчитать место карточки до последнего ответа (пример «почему поднялась»
        для защиты): это ещё один проход по кандидатам. None — игры кончились.
        """
        from .panel import explain

        liked, disliked, genres, shown = list(liked), list(disliked), list(genres), list(shown)
        choice = self._choose(liked, disliked, genres, shown, 1, personal)
        if personal:
            self._remember_selection((liked, disliked, genres, shown), self.selection_scores(choice.scores, shown))
        if not choice.rows:
            return None
        i = choice.rows[0]
        card = self._card(i, float(choice.adjusted[i]), self.rows(liked) if personal else [])
        return card, explain(self, choice, liked, disliked, genres, shown, personal, compare_previous)

    def profile_view(
        self,
        liked: Iterable[int] = (),
        disliked: Iterable[int] = (),
        genres: Iterable[str] = (),
        shown: Iterable[int] = (),
        personal: bool = True,
        include_vector: bool = False,
    ) -> dict:
        """Профиль в векторах понятными срезами для панели (#43), по схеме Profile из docs/openapi.yaml."""
        from .panel import profile_view

        return profile_view(self, list(liked), list(disliked), list(genres), list(shown), personal, include_vector)

    def game_map(self, sample: int | None = None, seed: int = 0) -> list[dict]:
        """Точки всех игр на карте (#43) для GET /api/map: app_id, x, y и главный жанр."""
        from .panel import game_map

        return game_map(self, sample, seed)

    def _choose(
        self, liked: list[int], disliked: list[int], genres: list[str], shown: list[int], k: int, personal: bool
    ) -> Choice:
        if personal:
            s, parts = self._personal(liked, disliked, genres, shown)
        else:
            s = self.scores(liked, disliked, genres, personal=False)
            s[self.rows([*shown, *liked, *disliked])] = -np.inf
            parts = {}
        k = min(k, int(np.isfinite(s).sum()))
        if k <= 0:
            return Choice([], s, s, {}, **parts)
        diversity, developer_penalty = self._diversity_params()
        if personal and (diversity or developer_penalty):
            recent = self.rows(shown)[-self.recent :] if self.recent else []
            top, adjusted, first = self._diversify(s, recent, k, diversity, developer_penalty)
        else:
            top = np.argpartition(-s, k - 1)[:k]
            top = [int(i) for i in top[np.argsort(-s[top], kind="stable")]]
            m = min(int(np.isfinite(s).sum()), k + 3)
            best = np.argpartition(-s, m - 1)[:m]
            first = {int(i): float(s[i]) for i in best}
            adjusted = s
        return Choice(top, s, adjusted, first, **parts)

    def candidates(
        self,
        liked: Iterable[int],
        disliked: Iterable[int],
        genres: Iterable[str],
        shown: Iterable[int],
        exclude: Iterable[int] = (),
    ) -> tuple[np.ndarray, np.ndarray, Context, np.ndarray]:
        """Первый этап: CANDIDATES лучших по формуле среди непоказанных.

        Возвращает кандидатов (по убыванию), сырые скоры формулы, контекст в строках и скоры с ротацией
        жанров до первого «интересно» (показанные — −inf). exclude — строки, которые не брать в кандидаты,
        не считая их показанными (для метрики по хвосту в evaluate).
        """
        genres = list(genres)
        ctx = Context(self.rows(liked), self.rows(disliked), genres, self.rows(shown))
        formula = rank_scores(self.vectors, self.pop, ctx.liked, ctx.disliked, self.genre_seed(genres))
        s = formula.copy()
        if self.sequence is not None and ctx.liked:
            # #24: кандидаты — по формуле вместе с SASRec «что играют после этого» по «интересно» в порядке ответов
            ctx.seq = self.sequence.scores(ctx.liked)
            s = _z(formula) + self.sequence_weight * _z(ctx.seq)
        seen = list({*ctx.shown, *ctx.liked, *ctx.disliked})
        if self.rotate_genres and len(genres) > 1 and not ctx.liked:
            # до первого «интересно» — по очереди из каждого выбранного жанра
            s[self.genre_rows([genres[len(seen) % len(genres)]])] += GENRE_BOOST
        s[seen] = -np.inf
        s[list(exclude)] = -np.inf
        m = min(CANDIDATES, int(np.isfinite(s).sum()))
        if m <= 0:
            return np.empty(0, dtype=np.int64), formula, ctx, s
        cand = np.argpartition(-s, m - 1)[:m]
        return cand[np.argsort(-s[cand], kind="stable")], formula, ctx, s

    def personal_scores(
        self,
        liked: Iterable[int] = (),
        disliked: Iterable[int] = (),
        genres: Iterable[str] = (),
        shown: Iterable[int] = (),
        exclude: Iterable[int] = (),
    ) -> np.ndarray:
        """Скоры персональной выдачи без разнообразия; у не попавших в кандидаты и показанных — −inf.

        Без реранкера это формула (с ротацией жанров), с реранкером — его стандартизованные скоры.
        """
        return self._personal(list(liked), list(disliked), list(genres), list(shown), exclude)[0]

    def _personal(
        self, liked: list[int], disliked: list[int], genres: list[str], shown: list[int], exclude: Iterable[int] = ()
    ) -> tuple[np.ndarray, dict]:
        """personal_scores и промежуточные результаты для объяснения (поля Choice)."""
        cand, formula, ctx, boosted = self.candidates(liked, disliked, genres, shown, exclude)
        s = np.full(len(self.games), -np.inf, dtype=np.float64)
        parts: dict = {"cand": cand, "formula": formula, "ctx": ctx, "boosted": boosted}
        if not len(cand):
            return s, parts
        if self.ranker is None:
            s[cand] = boosted[cand]
            return s, parts
        x = features(self, ctx, cand, formula)
        raw, quality = self.ranker.predict(x), self._quality(cand)
        r = raw + quality
        s[cand] = (r - r.mean()) / (r.std() + 1e-9)  # одна шкала для MMR при любом наборе кандидатов
        return s, {**parts, "x": x, "ranker_raw": raw, "quality": quality}

    def ranker_scores(self, ctx: Context, rows: np.ndarray) -> np.ndarray:
        """Скоры реранкера для любых игр, не только кандидатов (для проверки на явных оценках)."""
        formula = rank_scores(self.vectors, self.pop, ctx.liked, ctx.disliked, self.genre_seed(ctx.genres))
        if self.sequence is not None and ctx.liked and ctx.seq is None:
            ctx.seq = self.sequence.scores(ctx.liked)
        return self.ranker.predict(features(self, ctx, rows, formula)) + self._quality(rows)

    def _quality(self, rows: np.ndarray) -> np.ndarray:
        """Поправка на качество к сырому скору реранкера: плавная прибавка и отсев худших."""
        q = self.quality_weight * self.quality_z[rows]
        if self.quality_floor:
            threshold = np.quantile(self.quality_z, self.quality_floor)
            q = q - FLOOR_PENALTY * (self.quality_z[rows] < threshold)
        return q

    def _remember_selection(self, state: tuple, sel: np.ndarray) -> None:
        cand = np.flatnonzero(np.isfinite(sel))
        key = tuple(tuple(x) for x in state)
        with self._selection_lock:
            self._selection_cache[key] = (cand, sel[cand])
            self._selection_cache.move_to_end(key)
            while len(self._selection_cache) > SELECTION_CACHE:
                self._selection_cache.popitem(last=False)

    def selection_rank(
        self, liked: list[int], disliked: list[int], genres: list[str], shown: list[int], row: int
    ) -> int | None:  # noqa: E501
        """Место строки в персональной выдаче (со штрафом за однообразие) для этого состояния; None — не кандидат.

        Берётся из кеша, если это состояние уже выбиралось через recommend(), иначе считается заново.
        """
        key = tuple(tuple(x) for x in (liked, disliked, genres, shown))
        with self._selection_lock:
            hit = self._selection_cache.get(key)
        if hit is None:
            s, _ = self._personal(liked, disliked, genres, shown)
            sel = self.selection_scores(s, shown)
            self._remember_selection((liked, disliked, genres, shown), sel)
            cand, values = np.flatnonzero(np.isfinite(sel)), sel[np.isfinite(sel)]
        else:
            cand, values = hit
        where = np.flatnonzero(cand == row)
        if not len(where):
            return None
        return int((values > values[where[0]]).sum()) + 1

    def _diversity_params(self) -> tuple[float, float]:
        if self.ranker is not None:
            return self.ranker_diversity, self.ranker_developer_penalty
        return self.diversity, self.developer_penalty

    def selection_scores(self, s: np.ndarray, shown: list[int]) -> np.ndarray:
        """Скоры, по которым выбирается следующая карточка: s со штрафом за похожесть на недавние и того же
        разработчика (первый шаг MMR) по всему каталогу. Для «было N-е место → стало M-е» (#43)."""
        diversity, developer_penalty = self._diversity_params()
        recent = self.rows(shown)[-self.recent :] if self.recent else []
        out = s.copy()
        cand = np.flatnonzero(np.isfinite(s))
        if not len(cand) or not recent:
            return out
        if diversity:
            out[cand] -= diversity * np.clip(self.vectors[cand] @ self.vectors[recent].T, 0, None).max(axis=1)
        last_dev = self.games[recent[-1]]["developer_id"]
        if developer_penalty and last_dev is not None:
            out[cand] -= developer_penalty * (self.developer[cand] == last_dev)
        return out

    def _diversify(
        self, s: np.ndarray, recent: list[int], k: int, diversity: float, developer_penalty: float
    ) -> tuple[list[int], np.ndarray, dict[int, float]]:
        """Жадный MMR: каждая следующая карточка — лучшая по скору за вычетом похожести на недавние.

        Возвращает выбранные строки, скоры со штрафом у выбранных и скоры кандидатов на первом шаге.
        """
        m = min(len(s), max(CANDIDATES, k))
        cand = np.argpartition(-s, m - 1)[:m]
        cand = cand[np.isfinite(s[cand])]
        base = s[cand].copy()
        dev = np.array([self.games[i]["developer_id"] for i in cand], dtype=object)
        picked: list[int] = []
        adjusted = s.copy()
        first: dict[int, float] = {}
        for _ in range(min(k, len(cand))):
            context = [*recent, *picked]
            pen = np.zeros(len(cand))
            if context and diversity:
                pen += diversity * np.clip(self.vectors[cand] @ self.vectors[context].T, 0, None).max(axis=1)
            if context and developer_penalty:
                last_dev = self.games[context[-1]]["developer_id"]
                pen += developer_penalty * ((dev == last_dev) & (last_dev is not None))
            score = base - pen
            score[np.isin(cand, picked)] = -np.inf
            if not first:
                best = np.argsort(-score, kind="stable")[:4]
                first = {int(cand[b]): float(score[b]) for b in best}
            j = int(np.argmax(score))
            picked.append(int(cand[j]))
            adjusted[cand[j]] = score[j]
        return picked, adjusted, first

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
            genres=[self._genre_title.get(n, n) for n in g["genre_names"] if n not in COLLECTIONS],
            image=g["image"],
            play_url=g["play_url"],
            score=score,
            because=because["app_id"] if because else None,
            because_title=because["title"] if because else None,
        )
