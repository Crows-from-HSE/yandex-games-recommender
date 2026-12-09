"""Эксперимент #18: что даёт адаптивной выдаче каждый вид данных платформы.

    uv run python -m recommender.synth.experiment            # ~10 мин, результаты в data/eval/synth.json

Синтетические игроки делятся на обучающих (по ним генерируются логи платформы) и новых (тестовых). Для
каждого сценария данных модель учится на логах заново, затем у каждого нового игрока — сессия из CARDS
карточек: выдача адаптируется после каждого ответа. «Понравилась» — истинная полезность мира U > 0.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import logs as platform_logs
from .adaptive import Session, feedback
from .learn import Scenario, train
from .real import from_real
from .world import Users, World, appeal, reason, utility

log = logging.getLogger(__name__)
CARDS = 30
PHASES = ((0, 10), (10, CARDS))
THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95)
SCENARIOS = [
    Scenario("только «интересно»"),
    Scenario("+ исход игры", outcome=True),
    Scenario("+ телеметрия и устройство", outcome=True, telemetry=True),
    Scenario("+ причины отказа", outcome=True, telemetry=True, reasons=True),
    Scenario("+ 5% случайного трафика", outcome=True, telemetry=True, reasons=True, random_share=0.05),
]


def _respond(world: World, users: Users, k: int, item: int, reason_share: float, rng) -> tuple[bool, bool, int]:
    u, i = np.array([k]), np.array([item])
    liked = bool(utility(world, users, u, i)[0] > 0)
    interested = bool(appeal(world, users, u, i)[0] > 0)
    why = -1
    if interested and not liked and rng.random() < reason_share:
        why = int(reason(world, users, u, i)[0])
    return liked, interested, why


def _summary(name: str, rows: list[tuple[int, float, bool, bool]]) -> dict:
    df = pd.DataFrame(rows, columns=["step", "p", "liked", "interested"])
    out = {"выдача": name}
    for a, b in PHASES:
        out[f"понравилась, карточки {a + 1}–{b}"] = df[(df.step >= a) & (df.step < b)].liked.mean()
    out["понравилась, все"] = df.liked.mean()
    out["понравилась среди «интересно»"] = df[df.interested].liked.mean()
    out["«интересно»"] = df.interested.mean()
    return out


def _confidence(name: str, rows) -> list[dict]:
    df = pd.DataFrame(rows, columns=["step", "p", "liked", "interested"])
    return [
        {"выдача": name, "порог уверенности": t, "доля карточек": (df.p >= t).mean(),
         "понравилась": df[df.p >= t].liked.mean() if (df.p >= t).any() else float("nan")}
        for t in THRESHOLDS
    ]  # fmt: skip


PRIOR_SCALES = (0.5, 1, 2, 4, 8, 16)
VALID_USERS = 200


def _sessions(model, world: World, users: Users, sc: Scenario, policy: str, rng, update: bool = True) -> list:
    rows = []
    for k in range(len(users)):
        sess = Session(model, world, users.genres[k], float(users.mobile[k]), rng)
        for step in range(CARDS):
            item, p = sess.next(policy)
            liked, interested, why = _respond(world, users, k, item, 0.5 if sc.reasons else 0.0, rng)
            if update:
                label, weight, taste = feedback(sc.outcome, sc.reasons, interested, liked, why)
                sess.update(item, label, weight, taste)
            rows.append((step, p, liked, interested))
    return rows


def tune_prior(model, world: World, users: Users, sc: Scenario, policy: str, rng) -> float:
    """Масштаб априорной неуверенности — по доле понравившихся на валидационных игроках."""
    best, best_rate = 1.0, -1.0
    for scale in PRIOR_SCALES:
        model.prior_scale = scale
        rate = np.mean([r[2] for r in _sessions(model, world, users, sc, policy, rng)])
        if rate > best_rate:
            best, best_rate = scale, rate
    model.prior_scale = best
    return best


def run(world: World, users: Users, train_n: int, test_n: int, policy: str, seed: int) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(users))
    train_users, test_users = users.subset(order[:train_n]), users.subset(order[train_n : train_n + test_n])
    valid_users = users.subset(order[train_n + test_n : train_n + test_n + VALID_USERS])
    t0 = time.time()
    summary, confidence = [], []

    # базовые выдачи: случайная, популярность, нынешний подход (публичные векторы, только «интересно»)
    for name in ("случайная", "популярность", "сейчас: публичные векторы + «интересно»"):
        rows = []
        for k in range(len(test_users)):
            shown, liked_v, disliked_v = [], [], []
            for step in range(CARDS):
                if name == "случайная":
                    item = int(rng.integers(world.n_items))
                elif name == "популярность":
                    item = int(np.argsort(-world.popularity)[step])
                else:
                    prof = np.zeros(world.public_taste.shape[1])
                    if liked_v:
                        prof += world.public_taste[liked_v].mean(0)
                    if disliked_v:
                        prof -= world.public_taste[disliked_v].mean(0)
                    s = world.public_taste @ prof + world.popularity + 0.5 * world.public_quality
                    s[shown] = -np.inf
                    item = int(np.argmax(s))
                shown.append(item)
                liked, interested, _ = _respond(world, test_users, k, item, 0.0, rng)
                (liked_v if interested else disliked_v).append(item)
                rows.append((step, np.nan, liked, interested))
        summary.append(_summary(name, rows))
        log.info("%s [%.0f с]", name, time.time() - t0)

    # потолок мира: оракул знает истинную полезность без шума (шум — настроение, его не знает никто)
    rows = []
    for k in range(len(test_users)):
        true = utility(world, test_users, np.full(world.n_items, k), np.arange(world.n_items), noise=False)
        for step, item in enumerate(np.argsort(-true)[:CARDS]):
            liked, interested, _ = _respond(world, test_users, k, int(item), 0.0, rng)
            rows.append((step, np.nan, liked, interested))
    summary.append(_summary("оракул: знает истинную полезность", rows))

    for sc in SCENARIOS:
        logs = platform_logs.generate(
            world, train_users, impressions=60, random_share=sc.random_share,
            reason_share=0.5 if sc.reasons else 0.0, seed=seed,
        )  # fmt: skip
        model, _ = train(world, train_users, logs, sc)
        scale = tune_prior(model, world, valid_users, sc, policy, rng)
        rows = _sessions(model, world, test_users, sc, policy, rng)
        summary.append({**_summary(sc.name, rows), "масштаб априорной неуверенности": scale})
        if sc is SCENARIOS[-1]:  # сколько даёт адаптивность: та же модель без обновления профиля
            frozen = _sessions(model, world, test_users, sc, policy, rng, update=False)
            summary.append(_summary(f"{sc.name}, без обновления профиля", frozen))
        if sc.outcome:  # в сценарии «только интересно» модель предсказывает интерес, не «понравится»
            confidence += _confidence(sc.name, rows)
        log.info("%s [%.0f с]", sc.name, time.time() - t0)
    return {"summary": pd.DataFrame(summary), "confidence": pd.DataFrame(confidence)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--train-users", type=int, default=20000)
    ap.add_argument("--test-users", type=int, default=1000)
    ap.add_argument("--policy", choices=["thompson", "greedy"], default="greedy")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=Path("data/eval/synth.json"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    world, users = from_real()
    tables = run(world, users, args.train_users, args.test_users, args.policy, args.seed)
    with pd.option_context("display.width", 250, "display.max_columns", 20):
        for name, df in tables.items():
            print(f"\n{name}\n{df.round(3).to_string(index=False)}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({k: v.to_dict(orient="records") for k, v in tables.items()}, ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    main()
