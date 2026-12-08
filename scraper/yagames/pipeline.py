"""Этапы сбора. Каждый этап берёт из БД только необработанное, поэтому перезапуск продолжает с места остановки."""

from __future__ import annotations

import asyncio
import csv
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from . import db
from .client import HttpStatusError, YandexGamesApi
from .parse import (
    PlayedGame,
    PlayerProfile,
    PlayerReview,
    PlayerStat,
    UgcAuthor,
    UgcReview,
    parse_catalog_page,
    parse_categories_from_html,
    parse_game_details,
    parse_game_reviews,
    parse_leaderboard,
    parse_leaderboard_names,
    parse_played_games,
    parse_player_profile,
    parse_player_reviews,
    parse_player_stat,
    parse_similar_games,
    parse_tags,
    parse_ugc_author_page,
)

log = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")

CHUNK = 200  # элементов между коммитами
DETAILS_BATCH = 100  # максимум appIDs в одном get_games
UGC_PAGE = 30  # размер страницы отзывов на reviews.yandex.ru
PROFILE_PAGES_MAX = 20  # страховка от бесконечного hasNext
DIGEST_PAGE = 100
DIGEST_OFFSET_CAP = 1000  # с offset >= 1000 digest отвечает 500
# Каждая сортировка видит свои первые 1000 отзывов. Для крупных игр объединяем несколько окон
DIGEST_EXTRA_RANKINGS = ("by_time", "by_rating_asc", "by_rating_desc")
SIMILAR_COUNT = 30

# Индикатор прогресса (progress.py) подписывается на события этапов: (этап, готово, всего, сбоев)
on_progress: Callable[[str, int, int, int], None] | None = None


@dataclass(frozen=True)
class Settings:
    limit: int | None
    ugc_max_reviews: int


async def _process(
    conn: sqlite3.Connection,
    stage: str,
    items: Sequence[T],
    fetch: Callable[[T], Awaitable[R]],
    save: Callable[[T, R], None],
) -> None:
    total = len(items)
    log.info("stage=%s pending=%d", stage, total)
    if on_progress is not None:
        on_progress(stage, 0, total, 0)
    failed = 0
    for start in range(0, total, CHUNK):
        chunk = items[start : start + CHUNK]
        results = await asyncio.gather(*(fetch(x) for x in chunk), return_exceptions=True)
        for item, res in zip(chunk, results, strict=True):
            if isinstance(res, Exception):
                failed += 1
                log.error("stage=%s item=%r error=%s", stage, item, res)
                continue
            if isinstance(res, BaseException):
                raise res
            save(item, res)
        conn.commit()
        done = min(start + CHUNK, total)
        log.info("stage=%s progress=%d/%d failed=%d", stage, done, total, failed)
        if on_progress is not None:
            on_progress(stage, done, total, failed)


def _pending(conn: sqlite3.Connection, sql: str, limit: int | None) -> list:
    if limit is not None:
        sql += f" LIMIT {int(limit)}"
    return [row[0] if len(row) == 1 else tuple(row) for row in conn.execute(sql)]


async def stage_catalog(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    db.save_categories(conn, parse_categories_from_html(await api.main_page_html()))
    db.save_tags(conn, parse_tags(await api.tags()))
    page_size = 100
    games, total_pages = parse_catalog_page(await api.all_games(1, page_size), first_rank=1)
    db.save_catalog_games(conn, games)
    conn.commit()
    last = total_pages if s.limit is None else min(total_pages, s.limit)
    await _process(
        conn,
        "catalog",
        list(range(2, last + 1)),
        lambda page: api.all_games(page, page_size),
        lambda page, payload: db.save_catalog_games(
            conn, parse_catalog_page(payload, first_rank=(page - 1) * page_size + 1)[0]
        ),
    )


async def stage_details(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    ids = _pending(conn, "SELECT app_id FROM games WHERE details_status IS NULL ORDER BY app_id", s.limit)
    batches = [tuple(ids[i : i + DETAILS_BATCH]) for i in range(0, len(ids), DETAILS_BATCH)]

    def save(batch: tuple[int, ...], payload: dict) -> None:
        got = set()
        for item in payload.get("games", []):
            details = parse_game_details(item)
            db.save_game_details(conn, details)
            got.add(details.brief.app_id)
        db.mark_details_missing(conn, [a for a in batch if a not in got])

    await _process(conn, "details", batches, lambda b: api.get_games(list(b)), save)


@dataclass(frozen=True)
class _GameReviews:
    reviews: list[UgcReview]
    authors: list[UgcAuthor]


async def _fetch_reviews_window(
    api: YandexGamesApi, app_id: int, ranking: str | None, reviews: dict[str, UgcReview], authors: dict[str, UgcAuthor]
) -> bool:
    """Листает одну сортировку до конца или до потолка offset. True, если упёрлись в потолок."""
    for offset in range(0, DIGEST_OFFSET_CAP, DIGEST_PAGE):
        page = parse_game_reviews(await api.game_reviews(app_id, offset, DIGEST_PAGE, ranking), app_id)
        reviews.update((r.review_id, r) for r in page.reviews)
        authors.update((a.author_id, a) for a in page.authors)
        if page.page_size < DIGEST_PAGE:
            return False
    return True


async def _fetch_game_reviews(api: YandexGamesApi, app_id: int) -> _GameReviews:
    reviews: dict[str, UgcReview] = {}
    authors: dict[str, UgcAuthor] = {}
    if await _fetch_reviews_window(api, app_id, None, reviews, authors):
        for ranking in DIGEST_EXTRA_RANKINGS:
            await _fetch_reviews_window(api, app_id, ranking, reviews, authors)
    return _GameReviews(list(reviews.values()), list(authors.values()))


async def stage_game_reviews(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    ids = _pending(
        conn,
        "SELECT app_id FROM games WHERE in_catalog=1 AND reviews_fetched_at IS NULL ORDER BY rating_count DESC",
        s.limit,
    )

    def save(app_id: int, res: _GameReviews) -> None:
        db.save_ugc_reviews(conn, res.reviews, res.authors)
        db.mark_game_reviews_fetched(conn, app_id)

    await _process(conn, "game_reviews", ids, lambda a: _fetch_game_reviews(api, a), save)


async def stage_similar(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    ids = _pending(
        conn, "SELECT app_id FROM games WHERE in_catalog=1 AND similar_fetched_at IS NULL ORDER BY app_id", s.limit
    )
    await _process(
        conn,
        "similar",
        ids,
        lambda a: api.similar_games(a, SIMILAR_COUNT),
        lambda app_id, payload: db.save_similar_games(conn, app_id, parse_similar_games(payload)),
    )


async def stage_leaderboards(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    ids = _pending(
        conn,
        "SELECT app_id FROM games WHERE in_catalog=1 AND has_leaderboards=1 "
        "AND boards_fetched_at IS NULL ORDER BY rating_count DESC",
        s.limit,
    )
    await _process(
        conn,
        "leaderboards_list",
        ids,
        api.leaderboards,
        lambda app_id, payload: db.save_leaderboards(conn, app_id, parse_leaderboard_names(payload)),
    )
    boards = _pending(conn, "SELECT app_id, name FROM leaderboards WHERE fetched_at IS NULL", s.limit)
    await _process(
        conn,
        "leaderboards",
        boards,
        lambda b: api.leaderboard(*b),
        lambda b, payload: db.save_leaderboard_entries(conn, b[0], b[1], parse_leaderboard(payload)),
    )


@dataclass(frozen=True)
class _PlayerData:
    profile: PlayerProfile
    stat: PlayerStat
    played: list[PlayedGame]
    reviews: list[PlayerReview]


async def _fetch_player(api: YandexGamesApi, nickname: str) -> _PlayerData | str:
    try:
        profile = parse_player_profile(await api.player_profile(nickname))
        stat = parse_player_stat(await api.player_stat(nickname))
        played: list[PlayedGame] = []
        reviews: list[PlayerReview] = []
        for page in range(1, PROFILE_PAGES_MAX + 1):
            chunk, has_next = parse_played_games(await api.player_played_games(nickname, page))
            played += chunk
            if not has_next:
                break
        for page in range(1, PROFILE_PAGES_MAX + 1):
            chunk, has_next = parse_player_reviews(await api.player_reviews(nickname, page))
            reviews += chunk
            if not has_next:
                break
    except HttpStatusError as e:
        if e.status == 403:
            return "private"
        if e.status == 404:
            return "missing"
        raise
    return _PlayerData(profile, stat, played, reviews)


async def stage_players(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    nicks = _pending(conn, "SELECT nickname FROM players WHERE status IS NULL ORDER BY nickname", s.limit)

    def save(nickname: str, res: _PlayerData | str) -> None:
        if isinstance(res, str):
            db.mark_player(conn, nickname, res)
        else:
            db.save_player(conn, nickname, res.profile, res.stat, res.played, res.reviews)

    await _process(conn, "players", nicks, lambda n: _fetch_player(api, n), save)


@dataclass(frozen=True)
class _UgcAuthorData:
    gamer_level: int | None
    reviews_count: int | None
    total: int
    reviews: list[UgcReview]
    profile_raw: str


async def _fetch_ugc_author(api: YandexGamesApi, author_id: str, max_reviews: int) -> _UgcAuthorData | str:
    reviews: dict[str, UgcReview] = {}
    offset, total, level, count, raw = 0, 0, None, None, ""
    try:
        while True:
            page = parse_ugc_author_page(await api.ugc_game_reviews(author_id, offset, UGC_PAGE), author_id)
            total, level, count, raw = page.soft_reviews_total, page.gamer_level, page.reviews_count, page.profile_raw
            reviews.update((r.review_id, r) for r in page.reviews)
            offset += UGC_PAGE
            # страницы бывают короче limit, поэтому ориентир общий счётчик, а не размер страницы
            if page.page_size == 0 or offset >= min(total, max_reviews):
                break
    except HttpStatusError as e:
        if e.status in (403, 404):
            return "private" if e.status == 403 else "missing"
        raise
    return _UgcAuthorData(level, count, total, list(reviews.values()), raw)


async def stage_ugc_authors(api: YandexGamesApi, conn: sqlite3.Connection, s: Settings) -> None:
    authors = _pending(conn, "SELECT author_id FROM ugc_authors WHERE status IS NULL ORDER BY author_id", s.limit)

    def save(author_id: str, res: _UgcAuthorData | str) -> None:
        if isinstance(res, str):
            db.finish_ugc_author(conn, author_id, res)
            return
        db.save_ugc_reviews(conn, res.reviews, [])
        db.finish_ugc_author(conn, author_id, "ok", res.gamer_level, res.reviews_count, res.total, res.profile_raw)

    await _process(conn, "ugc_authors", authors, lambda a: _fetch_ugc_author(api, a, s.ugc_max_reviews), save)


EXPORT_TABLES = (
    "games",
    "categories",
    "game_categories",
    "tags",
    "game_tags",
    "similar_games",
    "players",
    "player_games",
    "player_reviews",
    "leaderboards",
    "leaderboard_entries",
    "ugc_authors",
    "ugc_reviews",
    "interactions",
)


def export_csv(conn: sqlite3.Connection, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for table in EXPORT_TABLES:
        cur = conn.execute(f"SELECT * FROM {table}")
        cols = [d[0] for d in cur.description]
        keep = [i for i, c in enumerate(cols) if c != "raw"]  # полный JSON остаётся в sqlite
        path = out_dir / f"{table}.csv"
        rows = 0
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow([cols[i] for i in keep])
            for row in cur:
                w.writerow([row[i] for i in keep])
                rows += 1
        log.info("export table=%s rows=%d path=%s", table, rows, path)


STAGES: dict[str, Callable[[YandexGamesApi, sqlite3.Connection, Settings], Awaitable[None]]] = {
    "catalog": stage_catalog,
    "details": stage_details,
    "reviews": stage_game_reviews,
    "similar": stage_similar,
    "leaderboards": stage_leaderboards,
    "players": stage_players,
    "ugc": stage_ugc_authors,
}
# details в конце дозаполняет игры, найденные только в профилях и похожих.
# ugc в полный прогон не входит: все отзывы на игры уже приходят из digest,
# а профили авторов добавляют только счётчики по другим разделам ценой ~1 запроса на автора
FULL_RUN = ("catalog", "details", "reviews", "similar", "leaderboards", "players", "details")
