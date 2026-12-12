"""Сравнение по протоколу ТЗ: Precision@5 на тестовых профилях — персональная выдача против фиксированного порядка.

Протокол (docs/precision5.md):
1. Тестовые профили — любитель одного жанра. Подходящая игра — игра, у которой в каталоге Яндекс Игр есть
   этот жанр: разметка по правилу, от модели не зависит, сохраняется вместе с проектом (testset.json).
2. Игры делятся на две непересекающиеся части. Обратная связь: профиль отвечает «интересно» на 5 подходящих
   популярных игр и «неинтересно» на 5 неподходящих. Проверочный набор: 300 других игр, общий для всех
   профилей и всех методов.
3. Ранжируются только игры проверочного набора. Его метки при построении профиля не используются, веса
   модели обучены заранее на историях игроков и здесь не настраиваются.
4. Precision@5 = подходящих среди первых пяти / 5 — по каждому профилю, среднее и время расчёта выдачи.

Запуск: uv run python -m recommender precision5 --artifacts data/release/model
"""

from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .data import COLLECTIONS
from .model import Recommender

K = 5
CHECK_SIZE = 300  # игр в проверочном наборе
PER_PROFILE = 30  # подходящих игр каждого профиля в проверочном наборе (остальное — случайные игры)
FEEDBACK = 5  # по столько «интересно» и «неинтересно» в обратной связи
POOL = 3000  # обратная связь — из самых популярных игр: их тестовый игрок скорее узнает
SEED = 0
REPEATS = 20  # замеров времени на профиль

PROFILES = (
    ("puzzles", "Любитель головоломок"),
    ("race", "Любитель гонок"),
    ("action", "Любитель боевиков"),
    ("for_girls", "Игры для девочек"),
    ("horrors", "Любитель хорроров"),
)

TESTSET_FILE = Path("docs/data/precision5/testset.json")
RESULTS_FILE = Path("docs/data/precision5/results.json")


def make_testset(
    rec: Recommender,
    profiles: tuple[tuple[str, str], ...] = PROFILES,
    check_size: int = CHECK_SIZE,
    per_profile: int = PER_PROFILE,
    feedback: int = FEEDBACK,
    pool: int = POOL,
    seed: int = SEED,
) -> dict:
    """Тестовые данные: профили, обратная связь, проверочный набор и разметка. Создаются один раз и хранятся."""
    rng = np.random.default_rng(seed)
    in_genre = {g: set(rec.genre_rows([g]).tolist()) for g, _ in profiles}
    popular = [int(i) for i in np.argsort(-rec.pop, kind="stable")[:pool]]

    taken: set[int] = set()
    plan = []
    for genre, title in profiles:
        pos_pool = [i for i in popular if i in in_genre[genre] and i not in taken]
        neg_pool = [i for i in popular if i not in in_genre[genre] and i not in taken]
        pos = [int(i) for i in rng.choice(pos_pool, feedback, replace=False)]
        neg = [int(i) for i in rng.choice(neg_pool, feedback, replace=False)]
        taken.update(pos + neg)
        plan.append((genre, title, pos, neg))

    rest = np.array([i for i in range(len(rec.games)) if i not in taken])
    check: list[int] = []
    for genre, _ in profiles:  # чтобы у каждого профиля было на чём считать
        candidates = [i for i in rest if i in in_genre[genre] and i not in check]
        check += [int(i) for i in rng.choice(candidates, min(per_profile, len(candidates)), replace=False)]
    others = [int(i) for i in rest if i not in set(check)]
    check += [int(i) for i in rng.choice(others, max(0, check_size - len(check)), replace=False)]
    check = sorted(set(check))

    def game(i: int) -> dict:
        g = rec.games[i]
        return {
            "id": g["app_id"],
            "title": g["title"],
            "description": g["description"],
            "genres": [rec._genre_title.get(n, n) for n in g["genre_names"] if n not in COLLECTIONS],
            "genre_names": g["genre_names"],
            "url": g["play_url"],
        }

    feedback_rows = sorted(taken)
    return {
        "meta": {
            "note": "ТЕСТОВЫЕ ДАННЫЕ для сравнения по протоколу ТЗ (Precision@5). Игры — публичный каталог Яндекс Игр.",
            "rule": "подходящая игра — игра, у которой в каталоге Яндекс Игр есть жанр профиля",
            "seed": seed,
            "k": K,
            "check_size": len(check),
            "feedback_per_answer": feedback,
            "feedback_pool": f"{pool} самых популярных игр",
            "model_built_at": rec.meta.get("built_at"),
        },
        "profiles": [
            {
                "id": genre,
                "title": title,
                "genre": rec._genre_title.get(genre, genre),
                "interesting": [rec.games[i]["app_id"] for i in pos],
                "not_interesting": [rec.games[i]["app_id"] for i in neg],
                "relevant_in_check": [rec.games[i]["app_id"] for i in check if i in in_genre[genre]],
            }
            for genre, title, pos, neg in plan
        ],
        "check_set": [rec.games[i]["app_id"] for i in check],
        "catalog": [game(i) for i in sorted(set(check) | set(feedback_rows))],
    }


@dataclass
class Method:
    name: str
    title: str
    top: dict[str, list[int]] = field(default_factory=dict)  # профиль → первые K app_id
    precision: dict[str, float] = field(default_factory=dict)


def _top(scores: np.ndarray, rows: np.ndarray, k: int) -> list[int]:
    order = rows[np.argsort(-scores[rows], kind="stable")]
    return [int(i) for i in order if np.isfinite(scores[i])][:k]


def evaluate(rec: Recommender, testset: dict, k: int = K, repeats: int = REPEATS) -> dict:
    """Precision@k всех методов на одном проверочном наборе, по профилям и в среднем, и время выдачи."""
    check = np.array(rec.rows(testset["check_set"]))
    exclude = np.setdiff1d(np.arange(len(rec.games)), check)  # всё, что не в проверочном наборе, не ранжируем
    formula = copy.copy(rec)
    formula.ranker = None  # первый этап без реранкера: векторы + популярность (+ SASRec)

    popularity_order = rec.pop.astype(np.float64)
    catalog_order = -np.array([g["app_id"] for g in rec.games], dtype=np.float64)  # порядок файла каталога, по id

    methods = {
        "model": Method("model", "Итоговая модель (по ответам)"),
        "model_genre": Method("model_genre", "Итоговая модель (только жанр на онбординге, без ответов)"),
        "formula": Method("formula", "Формула без реранкера (по ответам)"),
        "popularity": Method("popularity", "Популярность — фиксированный порядок, одинаковый для всех"),
        "catalog": Method("catalog", "Порядок файла каталога (по id) — фиксированный, одинаковый для всех"),
    }
    times: list[float] = []
    rows_out = []
    for profile in testset["profiles"]:
        pid = profile["id"]
        liked, disliked = profile["interesting"], profile["not_interesting"]
        shown = [*liked, *disliked]
        relevant = set(profile["relevant_in_check"])

        start = time.perf_counter()
        s = rec.personal_scores(liked, disliked, [], shown, exclude=exclude)
        times.append((time.perf_counter() - start) * 1000)
        for _ in range(repeats - 1):
            start = time.perf_counter()
            rec.personal_scores(liked, disliked, [], shown, exclude=exclude)
            times.append((time.perf_counter() - start) * 1000)

        scores = {
            "model": s,
            "model_genre": rec.personal_scores([], [], [pid], [], exclude=exclude),
            "formula": formula.personal_scores(liked, disliked, [], shown, exclude=exclude),
            "popularity": popularity_order,
            "catalog": catalog_order,
        }
        for name, method in methods.items():
            top = [rec.games[i]["app_id"] for i in _top(scores[name], check, k)]
            method.top[pid] = top
            method.precision[pid] = sum(a in relevant for a in top) / k
        rows_out.append(
            {
                "profile": pid,
                "title": profile["title"],
                "relevant_share": round(len(relevant) / len(check), 3),
                **{name: m.precision[pid] for name, m in methods.items()},
            }
        )

    titles = {g["app_id"]: g["title"] for g in rec.games}
    return {
        "k": k,
        "check_size": int(len(check)),
        "model_built_at": rec.meta.get("built_at"),
        "ranker": rec.ranker is not None,
        "sequence": rec.sequence is not None,
        "profiles": rows_out,
        "mean": {name: round(float(np.mean(list(m.precision.values()))), 3) for name, m in methods.items()},
        "methods": {name: m.title for name, m in methods.items()},
        "top": {name: {pid: [titles[a] for a in top] for pid, top in m.top.items()} for name, m in methods.items()},
        "latency_ms": {
            "p50": round(float(np.percentile(times, 50)), 2),
            "p95": round(float(np.percentile(times, 95)), 2),
            "calls": len(times),
            "what": "ранжирование проверочного набора итоговой моделью (кандидаты, реранкер), один поток",
        },
    }


def table(results: dict) -> str:
    """Таблица результатов в Markdown."""
    cols = ["model", "model_genre", "formula", "popularity", "catalog"]
    head = ["Профиль", "Доля подходящих", "Итоговая модель", "Только жанр", "Формула", "Популярность"]
    head.append("Порядок каталога")
    pct = lambda x: f"{x * 100:.0f}%"  # noqa: E731
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in results["profiles"]:
        lines.append("| " + " | ".join([r["title"], pct(r["relevant_share"]), *[pct(r[c]) for c in cols]]) + " |")
    mean = results["mean"]
    lines.append("| **Среднее** |  | " + " | ".join(f"**{pct(mean[c])}**" for c in cols) + " |")
    return "\n".join(lines)


def run(artifacts: Path, make: bool = False, root: Path = Path(".")) -> dict:
    rec = Recommender.load(artifacts)
    testset_path, results_path = root / TESTSET_FILE, root / RESULTS_FILE
    if make or not testset_path.exists():
        testset_path.parent.mkdir(parents=True, exist_ok=True)
        testset_path.write_text(json.dumps(make_testset(rec), ensure_ascii=False, indent=1), encoding="utf-8")
    testset = json.loads(testset_path.read_text(encoding="utf-8"))
    results = evaluate(rec, testset)
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return results
