"""CLI: python -m recommender {build,evaluate,demo}."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .data import DEFAULT_EXPORT, load

DEFAULT_ARTIFACTS = Path("artifacts")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="recommender", description="Рекомендации «Во что сыграть дальше?»")
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="собрать артефакты из CSV скрапера")
    b.add_argument("--data", type=Path, default=DEFAULT_EXPORT, help="папка с CSV скрапера")
    b.add_argument("--out", type=Path, default=DEFAULT_ARTIFACTS)

    e = sub.add_parser("evaluate", help="офлайн-сравнение персональной и базовой выдачи")
    e.add_argument("--data", type=Path, default=DEFAULT_EXPORT)
    e.add_argument("--users", type=int, default=2000, help="тестовых игроков для static")
    e.add_argument("--session-users", type=int, default=500, help="из них — для session")
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--out", type=Path, default=None, help="куда сохранить таблицы в JSON")

    d = sub.add_parser("demo", help="первые карточки по жанрам и лайкам, для проверки артефактов")
    d.add_argument("--artifacts", type=Path, default=DEFAULT_ARTIFACTS)
    d.add_argument("--genres", nargs="*", default=[], help="например: race action")
    d.add_argument("--liked", nargs="*", type=int, default=[], help="app_id")
    d.add_argument("--disliked", nargs="*", type=int, default=[], help="app_id")
    d.add_argument("-k", type=int, default=5)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    if args.command == "build":
        from .build import build

        rec = build(load(args.data))
        rec.save(args.out)
        logging.info("артефакты в %s: %d игр, векторы %s", args.out, len(rec.games), rec.vectors.shape)
    elif args.command == "evaluate":
        import pandas as pd

        from .evaluate import evaluate

        tables = evaluate(load(args.data), args.users, args.session_users, args.seed)
        with pd.option_context("display.width", 200):
            for name, df in tables.items():
                print(f"\n{name}\n{df.round(3).to_string(index=False)}")
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            payload = {k: v.to_dict(orient="records") for k, v in tables.items()}
            args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        from .model import Recommender

        rec = Recommender.load(args.artifacts)
        for personal in (False, True):
            print("\nперсональная" if personal else "базовая")
            for c in rec.next(args.liked, args.disliked, args.genres, k=args.k, personal=personal):
                because = f"  ← похожа на «{c.because_title}»" if c.because_title else ""
                print(f"  {c.app_id:>7}  {c.title} [{', '.join(c.genres)}]{because}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
