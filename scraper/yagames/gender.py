"""Пол игрока по имени в игровом профиле (#16). Имена на диск не пишутся — только nickname и m/f/пусто.

Готового поля «пол» в API Яндекс Игр нет: профиль отдаёт displayName («Имя Фамилия», как показывает Яндекс).
Пол выводится из него по словарю русских имён и фамилий (pymorphy3) и сразу забывается вместе с именем.

    python -m yagames.gender --players ../data/export/players.csv --out ../data/export/player_gender.csv

Прерванный прогон продолжается повторным запуском: уже записанные ники пропускаются.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import re
import sys
import time
from functools import lru_cache
from pathlib import Path

from .client import YandexGamesApi, new_session

log = logging.getLogger("yagames.gender")
CHUNK = 200
_WORD = re.compile(r"[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)?")


@lru_cache(maxsize=1)
def _morph():
    import pymorphy3

    return pymorphy3.MorphAnalyzer()


def _genders(word: str, kind: str) -> set[str]:
    """Роды слова как имени (Name) или фамилии (Surn) в именительном падеже."""
    out = set()
    for p in _morph().parse(word):
        g = p.tag.grammemes
        if kind in g and "nomn" in g and "sing" in g:
            out |= g & {"masc", "femn", "ms-f"}
    return out


def infer_gender(display_name: str | None) -> str | None:
    """'m', 'f' или None. Имя решает, фамилия — если имя двусмысленное (Саша) или его нет; противоречие — None."""
    words = _WORD.findall(display_name or "")[:3]
    by_name: set[str] = set()
    by_surname: set[str] = set()
    for w in words:
        by_name |= _genders(w, "Name") - {"ms-f"}
        by_surname |= _genders(w, "Surn") - {"ms-f"}
    name = next(iter(by_name)) if len(by_name) == 1 else None
    surname = next(iter(by_surname)) if len(by_surname) == 1 else None
    if name and surname and name != surname:
        return None
    gender = name or surname
    return {"masc": "m", "femn": "f"}.get(gender) if gender else None


def _done(out: Path) -> set[str]:
    if not out.exists():
        return set()
    with out.open(encoding="utf-8") as f:
        return {row["nickname"] for row in csv.DictReader(f)}


def _nicknames(players: Path) -> list[str]:
    with players.open(encoding="utf-8") as f:
        return [row["nickname"] for row in csv.DictReader(f) if row.get("status", "ok") == "ok"]


def run(players: Path, out: Path, concurrency: int = 8, request_timeout: float = 30.0) -> None:
    """Готовит список ников без пола и дописывает результаты в out по мере получения."""
    done = _done(out)
    todo = [n for n in _nicknames(players) if n not in done]
    log.info("профилей к обработке: %d (уже готово: %d)", len(todo), len(done))
    new_file = not out.exists()
    with out.open("a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["nickname", "gender"])
        asyncio.run(_fetch(todo, writer, f, concurrency, request_timeout))
    log.info("готово: %s", out)


async def _fetch(todo: list[str], writer, f, concurrency: int, request_timeout: float) -> None:
    total = len(todo)
    t0, stats = time.time(), {"m": 0, "f": 0, "": 0, "ошибка": 0}
    async with new_session(request_timeout) as session:
        api = YandexGamesApi(session, concurrency, "ru")
        for start in range(0, total, CHUNK):
            chunk = todo[start : start + CHUNK]
            results = await asyncio.gather(*(api.player_profile(n) for n in chunk), return_exceptions=True)
            for nick, res in zip(chunk, results, strict=True):
                if isinstance(res, Exception):
                    stats["ошибка"] += 1  # не пишем: следующий запуск попробует снова
                    continue
                gender = infer_gender(res.get("displayName")) or ""
                stats[gender] += 1
                writer.writerow([nick, gender])
            f.flush()
            done = min(start + CHUNK, total)
            speed = done / (time.time() - t0)
            log.info(
                "%d/%d (%.0f%%), %.1f профилей/с, осталось ~%.0f мин | м %d, ж %d, неизвестно %d, ошибок %d",
                done, total, 100 * done / total, speed, (total - done) / speed / 60,
                stats["m"], stats["f"], stats[""], stats["ошибка"],
            )  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="yagames.gender", description=__doc__.splitlines()[0])
    p.add_argument("--players", type=Path, required=True, help="players.csv из выгрузки")
    p.add_argument("--out", type=Path, required=True, help="куда писать nickname,gender")
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--timeout", type=float, default=30.0)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(args.players, args.out, args.concurrency, args.timeout)
    except KeyboardInterrupt:
        log.warning("прервано: записанное сохранено, повторный запуск продолжит")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
