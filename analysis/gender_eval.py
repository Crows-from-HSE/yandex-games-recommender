"""Эксперимент #16: помогает ли пол игрока рекомендациям.

Запуск из корня репо (нужны CSV скрапера и data/export/player_gender.csv; ~45 мин, первый раз ещё ~10 мин
на имитацию сессий для обучения):
    uv run python analysis/gender_eval.py

Три реранкера на одних и тех же обучающих данных: без пола (все признаки пола — пропуски), только доля
девушек среди игроков игры (пол игрока скрыт) и полный. Каждый проверяется на всех тестовых игроках
и отдельно на тех, у кого пол известен: в сервисе его укажут не все.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import replace
from pathlib import Path

import pandas as pd

from recommender import rerank
from recommender.build import build
from recommender.data import load, load_reviews
from recommender.evaluate import explicit_protocol, review_users, session_protocol, split, static_protocol

DATA = Path("data/export")
CACHE = Path("data/eval/cache")
OUT = Path("data/eval/gender.json")
SESSION_USERS = 500
log = logging.getLogger("gender_eval")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    t0 = time.time()
    ds = load(DATA)
    log.info("пол известен у %d игроков", len(ds.gender))
    train, tests, rtests = split(ds, 2000, 0, 5000)
    rec = build(train)
    known = [u for u in tests if u.gender]
    log.info("тест: %d игроков, из них с полом %d", len(tests), len(known))

    cache = CACHE / f"ranker-data-seed0-users5000-f{len(rerank.FEATURES)}.npz"
    if cache.exists():
        data = rerank.TrainingData.load(cache)
    else:
        data = rerank.simulate(rec, rtests)
        cache.parent.mkdir(parents=True, exist_ok=True)
        data.save(cache)
    log.info("обучающие данные: %d групп [%.0f с]", len(data.group), time.time() - t0)

    rankers = {
        "реранкер без пола": rerank.train(data.without(rerank.GENDER_FEATURES)),
        "реранкер: доля девушек у игры": rerank.train(data.without(["user_female", "gender_fit"])),
        "реранкер с полом": rerank.train(data),
    }
    full = rankers["реранкер с полом"]
    log.info(
        "важность признаков пола: %s", {f: round(v, 3) for f, v in full.importance() if f in rerank.GENDER_FEATURES}
    )
    reviewers = review_users(load_reviews(DATA, ds.games), 5000, 0)

    static, session, explicit = [], [], []
    runs = [("базовая: популярность", None, False), ("формула", None, True)] + [
        (k, v, True) for k, v in rankers.items()
    ]
    for name, model, personal in runs:
        rec.ranker = model
        for group, users in (("все", tests), ("пол известен", known)):
            row = {"выдача": name, "игроки": group}
            static.append({**row, **static_protocol(rec, users, personal)})
            session.append({**row, **session_protocol(rec, users[:SESSION_USERS], personal)})
        method = "popularity" if not personal else "ranker" if model else "formula"
        explicit.append({"выдача": name, **explicit_protocol(rec, reviewers, method)})
        log.info("%s [%.0f с]", name, time.time() - t0)

    # без пола на онбординге: игроки с известным полом, но модель его не знает
    rec.ranker = full
    blind = [replace(u, gender=None) for u in known]
    session.append({"выдача": "реранкер с полом, пол не указан", "игроки": "пол известен",
                    **session_protocol(rec, blind[:SESSION_USERS], True)})  # fmt: skip

    tables = {"static": pd.DataFrame(static), "session": pd.DataFrame(session), "explicit": pd.DataFrame(explicit)}
    tables["importance"] = pd.DataFrame(full.importance(), columns=["признак", "доля важности"])
    with pd.option_context("display.width", 300, "display.max_columns", 20):
        for k, v in tables.items():
            print(f"\n{k}\n{v.round(3).to_string(index=False)}")
    OUT.write_text(
        json.dumps({k: v.to_dict(orient="records") for k, v in tables.items()}, ensure_ascii=False, indent=2)
    )
    log.info("готово за %.0f мин: %s", (time.time() - t0) / 60, OUT)


if __name__ == "__main__":
    main()
