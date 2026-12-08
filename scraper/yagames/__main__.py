"""CLI: python -m yagames <stage|all|export> [флаги]."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from . import db
from .client import YandexGamesApi, new_session
from .pipeline import FULL_RUN, STAGES, Settings, export_csv
from .progress import PLAN, PLAN_ALL, run_full

log = logging.getLogger("yagames")

# данные кладём в корень тулзы, независимо от того, откуда запущено
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="yagames", description="Сбор датасета игр и игроков Яндекс Игр")
    p.add_argument("command", choices=[*STAGES, "all", "full", "export"])
    p.add_argument("--db", type=Path, default=Path(os.environ.get("YAGAMES_DB", DATA_DIR / "yagames.sqlite")))
    p.add_argument("--out", type=Path, default=DATA_DIR / "export", help="каталог для CSV (export)")
    p.add_argument("--concurrency", type=int, default=int(os.environ.get("YAGAMES_CONCURRENCY", "8")))
    p.add_argument("--limit", type=int, default=None, help="максимум элементов на этап, для пробного прогона")
    p.add_argument("--ugc-max-reviews", type=int, default=1000, help="потолок отзывов с одного UGC-автора")
    p.add_argument("--no-ugc", action="store_true", help="full: без этапа ugc, профилей авторов отзывов")
    p.add_argument("--lang", default="ru")
    p.add_argument("--timeout", type=float, default=30.0)
    args = p.parse_args(argv)
    if args.concurrency < 1:
        p.error("--concurrency must be >= 1")
    if args.limit is not None and args.limit < 1:
        p.error("--limit must be >= 1")
    return args


async def run(args: argparse.Namespace, console: logging.StreamHandler) -> None:
    conn = db.connect(args.db)
    try:
        if args.command == "export":
            export_csv(conn, args.out)
            return
        settings = Settings(limit=args.limit, ugc_max_reviews=args.ugc_max_reviews)
        async with new_session(args.timeout) as session:
            api = YandexGamesApi(session, args.concurrency, args.lang)
            if args.command == "full":
                # все этапы, включая ugc, со строкой прогресса; выгрузка — внутри run_full
                await run_full(api, conn, settings, PLAN_ALL if args.no_ugc else PLAN, args.out, console)
                return
            stages = FULL_RUN if args.command == "all" else (args.command,)
            for name in stages:
                log.info("stage=%s start", name)
                await STAGES[name](api, conn, settings)
        if args.command == "all":
            export_csv(conn, args.out)
    finally:
        conn.close()


def main() -> int:
    args = parse_args(sys.argv[1:])
    args.db.parent.mkdir(parents=True, exist_ok=True)
    console = logging.StreamHandler()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[console, logging.FileHandler(args.db.parent / "run.log", encoding="utf-8")],
    )
    try:
        asyncio.run(run(args, console))
    except KeyboardInterrupt:
        log.warning("interrupted: закоммиченные чанки сохранены, повторный запуск продолжит")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
