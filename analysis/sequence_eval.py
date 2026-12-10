"""Эксперимент #24: модель последовательности SASRec против формулы и их сочетание (статический протокол).

Запуск из корня репо (нужны CSV скрапера в data/export/ и torch: uv sync --group embed; ~20 мин):
    uv run --group embed python analysis/sequence_eval.py

Группы игроков — как в evaluate --ranker: SASRec учится только на обучающих (без тестовых и игроков реранкера).
Обученная модель кешируется в data/eval/cache/sasrec.pt.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from recommender.build import build
from recommender.data import load
from recommender.evaluate import HEAD, SEEDS, split
from recommender.model import rank_scores
from recommender.sequence import SeqConfig, SequenceModel, sequences

CACHE = Path("data/eval/cache/sasrec.pt")
OUT = Path("data/eval/sequence.json")  # по умолчанию; --cache и --out меняют пути для вариантов модели
log = logging.getLogger("sequence_eval")


def z(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / (x.std() + 1e-12)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--continue-training", action="store_true", help="дообучить сохранённую модель")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--dim", type=int, default=64)
    ap.add_argument("--layers", type=int, default=2)
    ap.add_argument("--heads", type=int, default=2)
    ap.add_argument("--patience", type=int, default=3)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--cache", type=Path, default=CACHE)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("recommender.build").setLevel(logging.WARNING)
    t0 = time.time()
    ds = load(Path("data/export"))
    train, tests, _ = split(ds, 2000, 0, 5000)
    rec = build(train)
    row = pd.Series(np.arange(len(rec.games)), index=[g["app_id"] for g in rec.games])
    seq = SequenceModel.load(args.cache) if args.cache.exists() else None
    if seq is None or args.continue_training:
        seqs = sequences(train.plays, row)
        log.info("историй для обучения: %d [%.0f с]", len(seqs), time.time() - t0)
        cfg = SeqConfig(
            epochs=args.epochs, dim=args.dim, layers=args.layers, heads=args.heads, patience=args.patience, lr=args.lr
        )
        seq = SequenceModel.train(seqs, len(rec.games), cfg, init=seq)
        args.cache.parent.mkdir(parents=True, exist_ok=True)
        seq.save(args.cache)
        seq.to_numpy().save(args.cache.with_suffix(".npz"))
    else:
        log.info("SASRec из %s", args.cache)

    head = set(np.argsort(-rec.pop)[:HEAD].tolist())
    scorers = {
        "популярность": lambda s, h: rec.pop.astype(float),
        "формула": lambda s, h: rank_scores(rec.vectors, rec.pop, s, []).astype(float),
        "SASRec": lambda s, h: h.astype(float),
    }
    for w in (0.5, 1.0, 2.0):
        scorers[f"формула + {w}·SASRec"] = lambda s, h, w=w: z(rank_scores(rec.vectors, rec.pop, s, [])) + w * z(h)
    rows = {name: {"hr": [], "ndcg": [], "tail": [], "recall300": []} for name in scorers}
    for k, u in enumerate(tests):
        seeds = rec.rows(u.history[:SEEDS])
        targets = set(rec.rows(u.history[SEEDS:]))
        h = seq.scores(seeds)
        for name, f in scorers.items():
            s = f(seeds, h)
            s[seeds] = -np.inf
            top = np.argsort(-s)[:300]
            hits = [i in targets for i in top[:10]]
            m = rows[name]
            m["hr"].append(any(hits))
            ideal = sum(1 / np.log2(j + 2) for j in range(min(len(targets), 10)))
            m["ndcg"].append(sum(x / np.log2(j + 2) for j, x in enumerate(hits)) / ideal)
            m["recall300"].append(len(targets.intersection(top.tolist())) / len(targets))
            if targets - head:
                s[list(head)] = -np.inf
                m["tail"].append(bool((targets - head).intersection(np.argsort(-s)[:10].tolist())))
        if (k + 1) % 500 == 0:
            log.info("%d/%d тестовых [%.0f с]", k + 1, len(tests), time.time() - t0)
    table = pd.DataFrame([
        {"метод": n, "HR@10": np.mean(m["hr"]), "NDCG@10": np.mean(m["ndcg"]),
         "HR@10 в хвосте": np.mean(m["tail"]), "полнота 300 кандидатов": np.mean(m["recall300"])}
        for n, m in rows.items()
    ])  # fmt: skip
    print(table.round(3).to_string(index=False))
    args.out.write_text(json.dumps(table.to_dict(orient="records"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
