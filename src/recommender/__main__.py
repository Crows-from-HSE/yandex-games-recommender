"""CLI: python -m recommender {build,evaluate,embed,sequence,demo,precision5}."""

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
    b.add_argument("--text-embeddings", type=Path, default=None, help="папка модели из embed вместо TF-IDF")
    b.add_argument("--ranker", action="store_true", help="обучить реранкер на отдельных игроках (~10 мин)")
    b.add_argument("--ranker-users", type=int, default=5000)
    b.add_argument("--sequence", type=Path, default=None, help="sasrec.npz из `recommender sequence`")

    q = sub.add_parser("sequence", help="обучить SASRec для build --sequence (нужен torch: uv sync --group embed)")
    q.add_argument("--data", type=Path, default=DEFAULT_EXPORT)
    q.add_argument("--ranker-users", type=int, default=5000, help="тот же отбор, что в build --ranker")
    q.add_argument("--out", type=Path, default=DEFAULT_ARTIFACTS / "sasrec.npz")
    q.add_argument("--epochs", type=int, default=80)

    e = sub.add_parser("evaluate", help="офлайн-сравнение персональной и базовой выдачи")
    e.add_argument("--data", type=Path, default=DEFAULT_EXPORT)
    e.add_argument("--users", type=int, default=2000, help="тестовых игроков для static")
    e.add_argument("--session-users", type=int, default=500, help="из них — для session")
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--out", type=Path, default=None, help="куда сохранить таблицы в JSON")
    e.add_argument("--text-embeddings", type=Path, default=None, help="папка модели из embed вместо TF-IDF")
    e.add_argument("--parts", choices=["hybrid", "content", "cf"], default="hybrid")
    e.add_argument("--meta-weight", type=float, default=None, help="вес жанров и тегов в контентных векторах")
    e.add_argument("--ranker", action="store_true", help="обучить реранкер и сравнить с формулой")
    e.add_argument("--ranker-users", type=int, default=5000)
    e.add_argument("--reviews", action="store_true", help="проверка на явных оценках из ugc_reviews.csv")
    e.add_argument("--cache-dir", type=Path, default=Path("data/eval/cache"), help="кеш обучающих данных реранкера")
    e.add_argument(
        "--sequence", type=Path, default=None, help="SASRec в numpy (sasrec.npz), обученный на том же разбиении"
    )

    m = sub.add_parser("embed", help="эмбеддинги описаний моделью предложений, с продолжением после прерывания")
    m.add_argument("--data", type=Path, default=DEFAULT_EXPORT)
    m.add_argument("--model", default="intfloat/multilingual-e5-base")
    m.add_argument("--out-dir", type=Path, default=Path("data/embeddings"))
    m.add_argument("--batch-size", type=int, default=32)

    d = sub.add_parser("demo", help="первые карточки по жанрам и лайкам, для проверки артефактов")
    d.add_argument("--artifacts", type=Path, default=DEFAULT_ARTIFACTS)
    d.add_argument("--genres", nargs="*", default=[], help="например: race action")
    d.add_argument("--liked", nargs="*", type=int, default=[], help="app_id")
    d.add_argument("--disliked", nargs="*", type=int, default=[], help="app_id")
    d.add_argument("-k", type=int, default=5)

    t = sub.add_parser("precision5", help="сравнение по протоколу ТЗ: Precision@5 на тестовых профилях")
    t.add_argument("--artifacts", type=Path, default=DEFAULT_ARTIFACTS)
    t.add_argument("--make-testset", action="store_true", help="заново создать тестовые данные (обычно не нужно)")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    if args.command == "build":
        from .build import build
        from .sequence import NumpySequence

        sequence = NumpySequence.load(args.sequence) if args.sequence else None
        if args.ranker:
            from .build import build_with_ranker

            rec = build_with_ranker(
                load(args.data), args.ranker_users, sequence=sequence, text_embeddings=args.text_embeddings
            )
        else:
            rec = build(load(args.data), text_embeddings=args.text_embeddings)
            rec.sequence = sequence
        rec.save(args.out)
        logging.info("артефакты в %s: %d игр, векторы %s", args.out, len(rec.games), rec.vectors.shape)
    elif args.command == "evaluate":
        import pandas as pd

        from .data import load_reviews
        from .evaluate import evaluate

        extra = {"text_embeddings": args.text_embeddings, "parts": args.parts}
        if args.meta_weight is not None:
            extra["meta_weight"] = args.meta_weight
        ds = load(args.data)
        reviews = load_reviews(args.data, ds.games) if args.reviews else None
        tables = evaluate(
            ds, args.users, args.session_users, args.seed,
            ranker=args.ranker, ranker_users=args.ranker_users, reviews=reviews,
            cache_dir=args.cache_dir, sequence=args.sequence, **extra,
        )  # fmt: skip
        with pd.option_context("display.width", 200):
            for name, df in tables.items():
                print(f"\n{name}\n{df.round(3).to_string(index=False)}")
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            payload = {k: v.to_dict(orient="records") for k, v in tables.items()}
            args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    elif args.command == "sequence":
        import pandas as pd

        from .build import ranker_players
        from .sequence import SeqConfig, SequenceModel, sequences

        ds = load(args.data)
        names = ranker_players(ds, args.ranker_users)
        row = pd.Series(range(len(ds.games)), index=ds.games.app_id)
        seqs = sequences(ds.plays[~ds.plays.nickname.isin(names)], row)
        model = SequenceModel.train(seqs, len(ds.games), SeqConfig(epochs=args.epochs))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        model.to_numpy().save(args.out)
        logging.info("SASRec в %s", args.out)
    elif args.command == "precision5":
        from .precision5 import RESULTS_FILE, TESTSET_FILE, run, table

        results = run(args.artifacts, make=args.make_testset)
        print(table(results))
        lat = results["latency_ms"]
        print(f"\nвремя выдачи: p50 {lat['p50']} мс, p95 {lat['p95']} мс ({lat['calls']} вызовов)")
        print(f"тестовые данные: {TESTSET_FILE}, результаты: {RESULTS_FILE}")
    elif args.command == "embed":
        from .embed import embed_resumable, model_dir, sentence_encoder, texts

        games = load(args.data).games
        encode, prefix = sentence_encoder(args.model, args.batch_size)
        embed_resumable(games.app_id.to_numpy(), texts(games, prefix), encode, model_dir(args.out_dir, args.model))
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
