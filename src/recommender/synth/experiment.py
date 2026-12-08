"""Эксперимент #18, #20: что даёт адаптивной выдаче каждый вид данных и каждый личный параметр профиля.

    uv run python -m recommender.synth.experiment            # ~15 мин, результаты в data/eval/synth.json

Синтетические игроки делятся на обучающих (по ним генерируются логи платформы), валидационных (подбор
масштаба априорной неуверенности) и новых (тест). Для каждого сценария модель учится на логах заново,
затем у каждого нового игрока — сессия из CARDS карточек: выдача адаптируется после каждого ответа.
«Понравилась» — истинная полезность мира U > 0, то есть игрок вернулся бы через неделю. Интервалы —
бутстреп по игрокам: в масштабе платформы 1 п.п. — тысячи людей, поэтому различаем разницу в 1 п.п.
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
from .world import Users, World, appeal, reason

log = logging.getLogger(__name__)
CARDS = 30
PHASES = ((0, 10), (10, CARDS))
THRESHOLDS = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)
PRIOR_SCALES = (0.5, 1, 2, 4, 8)
VALID_USERS = 300
BOOTSTRAP = 1000
RICH = dict(outcome=True, telemetry=True, reasons=True, random_share=0.05)
SCENARIOS = [
    Scenario("как в #18: возврат через неделю известен сразу", **RICH),
    Scenario("честно: сразу видны минуты и выход за 30 с", **RICH, immediate=True),
    Scenario("+ звёзды, если поставил", **RICH, immediate=True, stars=True),
    Scenario("+ личная чувствительность к рекламе", **RICH, immediate=True, stars=True, personal_ads=True),
    Scenario("+ сложность игры и личный навык", **RICH, immediate=True, stars=True, personal_ads=True, skill=True),
]
# Лучшая конфигурация по прогону на 60 000 игроках (docs/synthetic.md): личный навык против сложности
# вредит (−0,6 п.п.) — два лишних параметра профиля по нескольким сыгранным играм оцениваются шумно.
BEST = SCENARIOS[3]


def _respond(world: World, users: Users, k: int, item: int, reason_share: float, rng) -> tuple[bool, bool, dict, int]:
    """Истина «понравилась бы», «интересно» и исход игры (его платформа видит, только если игру открыли)."""
    u, i = np.array([k]), np.array([item])
    # общие случайные числа: игрок k и игра item получают одно и то же «настроение» во всех сценариях
    out = {key: v[0] for key, v in platform_logs.play_outcomes(world, users, u, i, rng, common=True).items()}
    interested = bool(appeal(world, users, u, i, common=True)[0] > 0)
    why = -1
    if interested and not out["liked"] and rng.random() < reason_share:
        why = int(reason(world, users, u, i)[0])
    return bool(out["liked"]), interested, out, why


def _sessions(model, world: World, users: Users, sc: Scenario, policy: str, rng, update: bool = True):
    """Строки (игрок, шаг, уверенность, понравилась, интересно) и среднее время шага в мс."""
    rows, spent, steps = [], 0.0, 0
    for k in range(len(users)):
        sess = Session(model, world, users.genres[k], float(users.mobile[k]), rng)
        for step in range(CARDS):
            t = time.perf_counter()
            item, p = sess.next(policy)
            spent += time.perf_counter() - t
            liked, interested, out, why = _respond(world, users, k, item, 0.5 if sc.reasons else 0.0, rng)
            if update:
                t = time.perf_counter()
                label, weight, mask = feedback(sc, model, interested, out if interested else None, why)
                sess.update(item, label, weight, mask)
                spent += time.perf_counter() - t
            steps += 1
            rows.append((k, step, p, liked, interested))
    return rows, 1000 * spent / max(steps, 1)


def tune_prior(model, world: World, users: Users, sc: Scenario, policy: str, rng) -> float:
    """Масштаб априорной неуверенности — по доле понравившихся на валидационных игроках."""
    best, best_rate = 1.0, -1.0
    for scale in PRIOR_SCALES:
        model.prior_scale = scale
        rate = np.mean([r[3] for r in _sessions(model, world, users, sc, policy, rng)[0]])
        if rate > best_rate:
            best, best_rate = scale, rate
    model.prior_scale = best
    return best


def _per_user(rows) -> np.ndarray:
    df = pd.DataFrame(rows, columns=["user", "step", "p", "liked", "interested"])
    return df.groupby("user").liked.mean().to_numpy()


def _ci(values: np.ndarray, rng) -> tuple[float, float]:
    means = values[rng.integers(0, len(values), (BOOTSTRAP, len(values)))].mean(1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def _summary(name: str, rows, rng, ms: float | None = None) -> dict:
    df = pd.DataFrame(rows, columns=["user", "step", "p", "liked", "interested"])
    lo, hi = _ci(_per_user(rows), rng)
    out = {"выдача": name, "понравилась": df.liked.mean(), "95% интервал": f"{lo:.3f}–{hi:.3f}"}
    for a, b in PHASES:
        out[f"карточки {a + 1}–{b}"] = df[(df.step >= a) & (df.step < b)].liked.mean()
    out["«интересно»"] = df.interested.mean()
    if ms is not None:
        out["мс на карточку"] = ms
    return out


def _confidence(name: str, rows) -> list[dict]:
    df = pd.DataFrame(rows, columns=["user", "step", "p", "liked", "interested"])
    return [
        {"выдача": name, "порог уверенности": t, "доля карточек": (df.p >= t).mean(),
         "понравилась": df[df.p >= t].liked.mean() if (df.p >= t).any() else float("nan")}
        for t in THRESHOLDS
    ]  # fmt: skip


def run(world: World, users: Users, train_n: int, test_n: int, policy: str, seed: int) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(users))
    train_users = users.subset(order[:train_n])
    test_users = users.subset(order[train_n : train_n + test_n])
    valid_users = users.subset(order[train_n + test_n : train_n + test_n + VALID_USERS])
    t0 = time.time()
    summary, confidence, per_user = [], [], {}

    for name in ("популярность", "сейчас: публичные векторы + «интересно»"):
        rows = []
        for k in range(len(test_users)):
            shown, liked_v, disliked_v = [], [], []
            for step in range(CARDS):
                if name == "популярность":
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
                liked, interested, _, _ = _respond(world, test_users, k, item, 0.0, rng)
                (liked_v if interested else disliked_v).append(item)
                rows.append((k, step, np.nan, liked, interested))
        summary.append(_summary(name, rows, rng))
        log.info("%s [%.0f с]", name, time.time() - t0)

    for sc in SCENARIOS:
        logs = platform_logs.generate(
            world, train_users, impressions=60, random_share=sc.random_share,
            reason_share=0.5 if sc.reasons else 0.0, seed=seed,
        )  # fmt: skip
        model, _ = train(world, train_users, logs, sc)
        scale = tune_prior(model, world, valid_users, sc, policy, rng)
        rows, ms = _sessions(model, world, test_users, sc, policy, rng)
        per_user[sc.name] = _per_user(rows)
        summary.append({**_summary(sc.name, rows, rng, ms), "масштаб неуверенности": scale})
        confidence += _confidence(sc.name, rows)
        if sc is SCENARIOS[-1]:  # сколько даёт адаптивность: та же модель без обновления профиля
            frozen, ms = _sessions(model, world, test_users, sc, policy, rng, update=False)
            per_user["без обновления профиля"] = _per_user(frozen)
            summary.append(_summary(f"{sc.name}, без обновления профиля", frozen, rng, ms))
        log.info("%s [%.0f с]", sc.name, time.time() - t0)

    # парные разницы: каждый сценарий против предыдущего на тех же игроках
    names = [sc.name for sc in SCENARIOS] + ["без обновления профиля"]
    pairs = [(names[k], names[k + 1]) for k in range(len(SCENARIOS) - 1)] + [(names[-1], names[-2])]
    diffs = []
    for a, b in pairs:
        d = per_user[b] - per_user[a]
        lo, hi = _ci(d, rng)
        diffs.append(
            {
                "было": a,
                "стало": b,
                "разница, п.п.": 100 * d.mean(),
                "95% интервал, п.п.": f"{100 * lo:+.1f}…{100 * hi:+.1f}",
            }
        )
    return {
        "summary": pd.DataFrame(summary),
        "differences": pd.DataFrame(diffs),
        "confidence": pd.DataFrame(confidence),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--train-users", type=int, default=60000)
    ap.add_argument("--test-users", type=int, default=3000)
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
    payload = {k: v.to_dict(orient="records") for k, v in tables.items()}
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
