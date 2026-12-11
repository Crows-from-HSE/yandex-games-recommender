"""Цифры итоговой модели для docs/model.pdf (#34): важность признаков, время на карточку, размер, пример сессии.

Запуск из корня репо (нужны CSV скрапера, SASRec и кеш обучающих данных реранкера из analysis/ranker_history.py):
    uv run python analysis/final_model_stats.py

Модель — та же, что в строке «сессии + история» ranker_history: векторы на обучающих игроках, SASRec
из data/eval/cache/sasrec.npz, реранкер на 5 000 отдельных игроках. Результат — data/eval/final-model.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
from pathlib import Path

import numpy as np

from recommender import rerank
from recommender.build import build
from recommender.data import load
from recommender.evaluate import split
from recommender.sequence import NumpySequence

CACHE = Path("data/eval/cache")
OUT = Path("data/eval/final-model.json")
TIMED_SESSIONS = 50  # тестовые игроки, у каждых — CARDS карточек с замером времени
CARDS = 20
DEMO_GENRES = ["race", "puzzles"]  # пример: выбрал гонки и головоломки, а нравятся только гонки и машины
DEMO_WORDS = ("гонк", "дрифт", "машин", "авто", "bmw", "тачк")
DEMO_CARDS = 10
log = logging.getLogger("final_model_stats")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    ds = load(Path("data/export"))
    train, tests, _ = split(ds, 2000, 0, 5000)
    rec = build(train)
    rec.sequence = NumpySequence.load(CACHE / "sasrec.npz")
    key = hashlib.sha1(",".join(rerank.FEATURES).encode()).hexdigest()[:10]
    prefix = CACHE / f"ranker-seed0-users5000-{key}"
    parts = [rerank.TrainingData.load(prefix.with_name(f"{prefix.name}-{n}.npz")) for n in ("sessions", "history")]
    data = rerank.TrainingData.concat(parts)
    t0 = time.time()
    rec.ranker = rerank.train(data, seed=0)
    train_seconds = time.time() - t0

    # время на карточку: настоящие сессии тестовых игроков («интересно», если игра есть в истории)
    times = []
    for u in tests[:TIMED_SESSIONS]:
        history = set(u.history)
        liked, disliked, shown = [], [], []
        for _ in range(CARDS):
            t = time.perf_counter()
            cards = rec.next(liked, disliked, u.genres, shown=shown)
            times.append(time.perf_counter() - t)
            a = cards[0].app_id
            shown.append(a)
            (liked if a in history else disliked).append(a)
    ms = 1000 * np.array(times)
    t = time.perf_counter()
    for _ in range(200):
        rec.sequence.scores(rec.rows(tests[0].history[:10]))
    sasrec_ms = 1000 * (time.perf_counter() - t) / 200

    with tempfile.TemporaryDirectory() as tmp:
        rec.save(Path(tmp))
        sizes = {p.name: p.stat().st_size for p in Path(tmp).iterdir()}

    # пример сессии: выбрал гонки и головоломки, «интересно» — гонкам и играм про машины
    demo, liked, disliked, shown = [], [], [], []
    for _ in range(DEMO_CARDS):
        c = rec.next(liked, disliked, DEMO_GENRES, shown=shown)[0]
        is_race = "race" in rec.games[rec.row[c.app_id]]["genre_names"]
        like = is_race or any(w in c.title.lower() for w in DEMO_WORDS)
        shown.append(c.app_id)
        (liked if like else disliked).append(c.app_id)
        demo.append({"title": c.title, "genres": c.genres, "like": like, "because": c.because_title})

    out = {
        "importance": [{"признак": f, "доля важности": float(v)} for f, v in rec.ranker.importance()],
        "trees": int(rec.ranker.booster.num_trees()),
        "train_seconds": train_seconds,
        "training": {"groups": int(len(data.group)), "rows": int(len(data.y)),
                     "groups_sessions": int(len(parts[0].group)), "groups_history": int(len(parts[1].group))},
        "card_ms": {"p50": float(np.percentile(ms, 50)), "p95": float(np.percentile(ms, 95)),
                    "mean": float(ms.mean()), "calls": len(ms)},
        "sasrec_ms": sasrec_ms,
        "artifact_bytes": sizes,
        "games": len(rec.games),
        "train_players": int(rec.meta["players"]),
        "demo": {"genres": DEMO_GENRES, "cards": demo},
    }  # fmt: skip
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("готово: %s; карточка p50 %.1f мс, p95 %.1f мс", OUT, out["card_ms"]["p50"], out["card_ms"]["p95"])


if __name__ == "__main__":
    main()
