"""Эксперимент #26: реранкер на игроках с историей. Варианты обучения и поправки на качество, все протоколы.

Запуск из корня репо (нужны CSV скрапера в data/export/ и SASRec из sequence_eval в data/eval/cache/sasrec.npz):
    uv run python analysis/ranker_history.py

Варианты (тестовые игроки, игроки реранкера и разбиение — как в evaluate --ranker):
  сессии            — текущий реранкер: учится только на имитации сессии с онбордингом
  сессии + история  — плюс группы «первые k игр истории — интересно» (rerank.history_groups)
Каждый — с поправкой на качество QUALITY_WEIGHT и без неё; для второго ещё промежуточные веса QUALITY_GRID
и обучение на половине игроков (растёт ли качество с данными). Результат дописывается в OUT после каждого
варианта; повторный запуск пропускает готовые, обучающие данные и модели берутся из кеша.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from recommender import rerank
from recommender.build import build
from recommender.data import load, load_reviews
from recommender.evaluate import explicit_protocol, review_users, session_protocol, split, static_protocol
from recommender.model import QUALITY_WEIGHT
from recommender.sequence import NumpySequence

CACHE = Path("data/eval/cache")
SEQUENCE = CACHE / "sasrec.npz"
OUT = Path("data/eval/ranker-history.json")
RANKER_USERS = 5000
SESSION_USERS = 500
QUALITY_GRID = (0.15, 0.3)  # между «без поправки» и QUALITY_WEIGHT: что теряем в «сыграет» ради «понравится»
log = logging.getLogger("ranker_history")


def cached(path: Path, make) -> rerank.TrainingData:
    if path.exists():
        log.info("обучающие данные из %s", path)
        return rerank.TrainingData.load(path)
    data = make()
    data.save(path)
    return data


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    t0 = time.time()
    ds = load(Path("data/export"))
    train, tests, ranker_tests = split(ds, 2000, 0, RANKER_USERS)
    rec = build(train)
    rec.sequence = NumpySequence.load(SEQUENCE)
    rusers = review_users(load_reviews(Path("data/export"), ds.games), 5000, 0)
    log.info("модель, SASRec и %d авторов отзывов [%.0f с]", len(rusers), time.time() - t0)

    key = hashlib.sha1(",".join(rerank.FEATURES).encode()).hexdigest()[:10]
    prefix = f"ranker-seed0-users{RANKER_USERS}-{key}"  # те же файлы, что у evaluate --ranker
    sessions = cached(CACHE / f"{prefix}-sessions.npz", lambda: rerank.simulate(rec, ranker_tests))
    history = cached(CACHE / f"{prefix}-history.npz", lambda: rerank.history_groups(rec, ranker_tests))
    log.info("групп: сессии %d, история %d [%.0f с]", len(sessions.group), len(history.group), time.time() - t0)
    datasets = {"сессии": sessions, "сессии + история": rerank.TrainingData.concat([sessions, history])}

    both = datasets["сессии + история"]
    half = both.users < RANKER_USERS // 2
    # половина игроков реранкера: растёт ли качество с числом игроков (стоит ли брать их больше)
    datasets["сессии + история, половина игроков"] = rerank.TrainingData(
        both.x[np.repeat(half, both.group)], both.y[np.repeat(half, both.group)], both.group[half], both.users[half]
    )

    results = json.loads(OUT.read_text()) if OUT.exists() else []
    done = {r["вариант"] for r in results}
    runs = [("формула + SASRec (вход реранкера)", None, 0.0)]
    for data_name in ("сессии", "сессии + история"):
        runs += [(data_name, data_name, QUALITY_WEIGHT), (f"{data_name}, без поправки на качество", data_name, 0.0)]
    runs += [(f"сессии + история, поправка {q}", "сессии + история", q) for q in QUALITY_GRID]
    runs += [("сессии + история, половина игроков", "сессии + история, половина игроков", QUALITY_WEIGHT)]
    models: dict[str, rerank.Ranker] = {}
    for name, data_name, quality in runs:
        if name in done:
            continue
        if data_name is not None and data_name not in models:
            models[data_name] = rerank.train(datasets[data_name], seed=0)
            imp = pd.DataFrame(models[data_name].importance(), columns=["признак", "доля важности"])
            log.info("важность признаков, %s:\n%s", data_name, imp.head(10).round(3).to_string(index=False))
        rec.ranker, rec.quality_weight = models.get(data_name), quality
        row = {"вариант": name, **static_protocol(rec, tests, True)}
        log.info("%s: статический готов [%.0f с]", name, time.time() - t0)
        row |= {f"сессия: {k}": v for k, v in session_protocol(rec, tests[:SESSION_USERS], True).items()}
        method = "ranker" if rec.ranker is not None else "formula"
        row |= explicit_protocol(rec, rusers, method)
        results.append({k: (float(v) if hasattr(v, "__float__") else v) for k, v in row.items()})
        OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2))
        log.info("%s готов [%.0f с]", name, time.time() - t0)
    cols = ["вариант", "HR@10", "NDCG@10", "HR@10 в хвосте", "сессия: всего из 60", "AUC 4–5★ против 1–2★"]
    print(pd.DataFrame(results)[cols].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
