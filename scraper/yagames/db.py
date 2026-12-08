"""SQLite-схема и запись. Все записи идемпотентны: повторный прогон даёт то же состояние."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .parse import (
    CatalogGame,
    Category,
    GameBrief,
    GameDetails,
    LeaderboardEntry,
    PlayedGame,
    PlayerProfile,
    PlayerReview,
    PlayerStat,
    Tag,
    UgcAuthor,
    UgcReview,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    app_id            INTEGER PRIMARY KEY,
    slug              TEXT NOT NULL,
    title             TEXT NOT NULL,
    developer_id      INTEGER,
    developer_name    TEXT,
    rating            REAL,
    rating_count      INTEGER,
    gq_rating         INTEGER,
    age_rating        TEXT,
    cover_url         TEXT,
    icon_url          TEXT,
    play_url          TEXT NOT NULL,
    description       TEXT,
    instruction       TEXT,
    seo_description   TEXT,
    game_url          TEXT,
    score_1           INTEGER,
    score_2           INTEGER,
    score_3           INTEGER,
    score_4           INTEGER,
    score_5           INTEGER,
    first_published   TEXT,
    languages         TEXT,
    has_leaderboards  INTEGER,
    has_purchases     INTEGER,
    in_catalog        INTEGER NOT NULL DEFAULT 0,  -- 0: игра известна только по профилям и похожим
    catalog_rank      INTEGER,                     -- позиция в разделе «Все игры», с 1
    details_status    TEXT,                        -- NULL | ok | missing
    reviews_fetched_at TEXT,
    boards_fetched_at TEXT,
    similar_fetched_at TEXT,
    raw               TEXT                         -- полный JSON get_games
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    title       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS game_categories (
    app_id      INTEGER NOT NULL REFERENCES games(app_id),
    category_id INTEGER NOT NULL,
    PRIMARY KEY (app_id, category_id)
);

-- Выдача «Похожие игры» самого Яндекса: готовый item-item бейзлайн
CREATE TABLE IF NOT EXISTS similar_games (
    app_id         INTEGER NOT NULL REFERENCES games(app_id),
    similar_app_id INTEGER NOT NULL REFERENCES games(app_id),
    position       INTEGER NOT NULL,  -- порядок внутри списка сервер слегка перемешивает
    PRIMARY KEY (app_id, similar_app_id)
);

CREATE TABLE IF NOT EXISTS tags (
    tag_id      INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    slug        TEXT NOT NULL,
    games_count INTEGER
);

CREATE TABLE IF NOT EXISTS game_tags (
    app_id INTEGER NOT NULL REFERENCES games(app_id),
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (app_id, tag_id)
);

-- Игроки из публичных игровых профилей, ключ: nickname
CREATE TABLE IF NOT EXISTS players (
    nickname                TEXT PRIMARY KEY,
    title                   TEXT,     -- «Геймер N уровня»
    gamer_level             INTEGER,
    status_text             TEXT,
    has_custom_avatar       INTEGER,
    background_id           TEXT,     -- косметика из магазина профиля
    frame_id                TEXT,
    registered_at           TEXT,
    registered_at_approx    INTEGER,
    days_on_platform        INTEGER,
    games_played_count      INTEGER,
    total_play_time_minutes INTEGER,
    play_streak_days        INTEGER,
    status                  TEXT,  -- NULL | ok | private | missing
    fetched_at              TEXT
);

CREATE TABLE IF NOT EXISTS player_games (
    nickname       TEXT NOT NULL REFERENCES players(nickname),
    app_id         INTEGER NOT NULL REFERENCES games(app_id),
    last_played_at TEXT,
    PRIMARY KEY (nickname, app_id)
);

CREATE TABLE IF NOT EXISTS player_reviews (
    nickname   TEXT NOT NULL REFERENCES players(nickname),
    app_id     INTEGER NOT NULL REFERENCES games(app_id),
    score      INTEGER NOT NULL,
    text       TEXT,
    lang       TEXT,
    created_at TEXT,
    changed_at TEXT,
    PRIMARY KEY (nickname, app_id)
);

CREATE TABLE IF NOT EXISTS leaderboards (
    app_id INTEGER NOT NULL REFERENCES games(app_id),
    name   TEXT NOT NULL,
    title  TEXT,
    fetched_at TEXT,
    PRIMARY KEY (app_id, name)
);

CREATE TABLE IF NOT EXISTS leaderboard_entries (
    app_id     INTEGER NOT NULL,
    board_name TEXT NOT NULL,
    nickname   TEXT NOT NULL REFERENCES players(nickname),
    rank       INTEGER NOT NULL,
    score      INTEGER NOT NULL,
    PRIMARY KEY (app_id, board_name, nickname),
    FOREIGN KEY (app_id, board_name) REFERENCES leaderboards(app_id, name)
);

-- Авторы отзывов Яндекс Отзывов (UGC), ключ: publicId. Отдельное от players пространство id
CREATE TABLE IF NOT EXISTS ugc_authors (
    author_id     TEXT PRIMARY KEY,
    gamer_level   INTEGER,
    reviews_count INTEGER,
    game_reviews_total INTEGER,
    profile_raw   TEXT,  -- счётчики отзывов по разделам и уровни, JSON
    status        TEXT,  -- NULL | ok | private | missing
    fetched_at    TEXT
);

CREATE TABLE IF NOT EXISTS ugc_reviews (
    review_id  TEXT PRIMARY KEY,
    app_id     INTEGER NOT NULL REFERENCES games(app_id),
    author_id  TEXT REFERENCES ugc_authors(author_id),
    rating     INTEGER NOT NULL,
    text       TEXT,
    lang       TEXT,
    created_at TEXT NOT NULL,
    likes      INTEGER,
    dislikes   INTEGER
);

CREATE INDEX IF NOT EXISTS ix_player_games_app ON player_games(app_id);
CREATE INDEX IF NOT EXISTS ix_similar_games_similar ON similar_games(similar_app_id);
CREATE INDEX IF NOT EXISTS ix_player_reviews_app ON player_reviews(app_id);
CREATE INDEX IF NOT EXISTS ix_ugc_reviews_app ON ugc_reviews(app_id);
CREATE INDEX IF NOT EXISTS ix_ugc_reviews_author ON ugc_reviews(author_id);

-- Единая таблица user-item для ML. user_key: 'p:<nickname>' или 'u:<author_id>'
CREATE VIEW IF NOT EXISTS interactions AS
    SELECT 'p:' || nickname AS user_key, app_id, 'played' AS kind, NULL AS value, last_played_at AS ts
      FROM player_games
    UNION ALL
    SELECT 'p:' || nickname, app_id, 'rating', score, created_at FROM player_reviews
    UNION ALL
    SELECT 'p:' || nickname, app_id, 'leaderboard', MIN(rank), NULL
      FROM leaderboard_entries GROUP BY nickname, app_id
    UNION ALL
    SELECT 'u:' || author_id, app_id, 'rating', rating, created_at
      FROM ugc_reviews WHERE author_id IS NOT NULL;
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


_BRIEF_COLS = tuple(GameBrief.__dataclass_fields__)
_BRIEF_UPDATE = ", ".join(f"{c}=excluded.{c}" for c in _BRIEF_COLS if c != "app_id")


def _upsert_brief(conn: sqlite3.Connection, brief: GameBrief, in_catalog: bool) -> None:
    cols = ", ".join(_BRIEF_COLS)
    params = ", ".join(f":{c}" for c in _BRIEF_COLS)
    conn.execute(
        f"INSERT INTO games ({cols}, in_catalog) VALUES ({params}, :in_catalog) "
        f"ON CONFLICT(app_id) DO UPDATE SET {_BRIEF_UPDATE}, "
        f"in_catalog=MAX(in_catalog, excluded.in_catalog)",
        {**asdict(brief), "in_catalog": int(in_catalog)},
    )


def ensure_game_stub(conn: sqlite3.Connection, app_id: int, slug: str, title: str) -> None:
    """Игра из профиля может отсутствовать в каталоге: заводим заглушку, details её дозаполнит."""
    conn.execute(
        "INSERT OR IGNORE INTO games (app_id, slug, title, play_url) VALUES (?, ?, ?, ?)",
        (app_id, slug, title, f"https://yandex.ru/games/app/{app_id}"),
    )


def save_categories(conn: sqlite3.Connection, categories: list[Category]) -> None:
    conn.executemany(
        "INSERT INTO categories VALUES (:category_id, :name, :title) "
        "ON CONFLICT(category_id) DO UPDATE SET name=excluded.name, title=excluded.title",
        [asdict(c) for c in categories],
    )


def save_tags(conn: sqlite3.Connection, tags: list[Tag]) -> None:
    conn.executemany(
        "INSERT INTO tags VALUES (:tag_id, :title, :slug, :games_count) "
        "ON CONFLICT(tag_id) DO UPDATE SET title=excluded.title, slug=excluded.slug, "
        "games_count=excluded.games_count",
        [asdict(t) for t in tags],
    )


def save_catalog_games(conn: sqlite3.Connection, games: list[CatalogGame]) -> None:
    for g in games:
        _upsert_brief(conn, g.brief, in_catalog=True)
        conn.execute("UPDATE games SET catalog_rank=? WHERE app_id=?", (g.catalog_rank, g.brief.app_id))
        # связи перезаписываем целиком, чтобы снятый тег не остался висеть
        conn.execute("DELETE FROM game_categories WHERE app_id = ?", (g.brief.app_id,))
        conn.execute("DELETE FROM game_tags WHERE app_id = ?", (g.brief.app_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO game_categories VALUES (?, ?)",
            [(g.brief.app_id, c) for c in g.category_ids],
        )
        conn.executemany(
            "INSERT OR IGNORE INTO game_tags VALUES (?, ?)",
            [(g.brief.app_id, t) for t in g.tag_ids],
        )


def save_game_details(conn: sqlite3.Connection, details: GameDetails) -> None:
    _upsert_brief(conn, details.brief, in_catalog=False)
    row = asdict(details)
    del row["brief"]
    row["app_id"] = details.brief.app_id
    row["has_leaderboards"] = int(details.has_leaderboards)
    row["has_purchases"] = int(details.has_purchases)
    sets = ", ".join(f"{c}=:{c}" for c in row if c != "app_id")
    conn.execute(f"UPDATE games SET {sets}, details_status='ok' WHERE app_id=:app_id", row)


def mark_details_missing(conn: sqlite3.Connection, app_ids: list[int]) -> None:
    conn.executemany("UPDATE games SET details_status='missing' WHERE app_id=?", [(a,) for a in app_ids])


def _ensure_ugc_author(conn: sqlite3.Connection, author: UgcAuthor) -> None:
    conn.execute(
        "INSERT INTO ugc_authors (author_id, gamer_level, reviews_count) VALUES (?, ?, ?) "
        "ON CONFLICT(author_id) DO UPDATE SET "
        "gamer_level=COALESCE(excluded.gamer_level, gamer_level), "
        "reviews_count=COALESCE(excluded.reviews_count, reviews_count)",
        (author.author_id, author.gamer_level, author.reviews_count),
    )


def save_ugc_reviews(conn: sqlite3.Connection, reviews: Sequence[UgcReview], authors: Sequence[UgcAuthor]) -> None:
    for a in authors:
        _ensure_ugc_author(conn, a)
    for r in reviews:
        ensure_game_stub(conn, r.app_id, str(r.app_id), r.game_title or "")
    conn.executemany(
        "INSERT INTO ugc_reviews VALUES "
        "(:review_id, :app_id, :author_id, :rating, :text, :lang, :created_at, :likes, :dislikes) "
        "ON CONFLICT(review_id) DO UPDATE SET rating=excluded.rating, text=excluded.text, "
        "likes=excluded.likes, dislikes=excluded.dislikes",
        [{k: v for k, v in asdict(r).items() if k != "game_title"} for r in reviews],
    )


def mark_game_reviews_fetched(conn: sqlite3.Connection, app_id: int) -> None:
    conn.execute("UPDATE games SET reviews_fetched_at=? WHERE app_id=?", (now_iso(), app_id))


def finish_ugc_author(
    conn: sqlite3.Connection,
    author_id: str,
    status: str,
    gamer_level: int | None = None,
    reviews_count: int | None = None,
    game_reviews_total: int | None = None,
    profile_raw: str | None = None,
) -> None:
    conn.execute(
        "UPDATE ugc_authors SET status=?, fetched_at=?, "
        "gamer_level=COALESCE(?, gamer_level), reviews_count=COALESCE(?, reviews_count), "
        "game_reviews_total=?, profile_raw=? WHERE author_id=?",
        (status, now_iso(), gamer_level, reviews_count, game_reviews_total, profile_raw, author_id),
    )


def save_similar_games(conn: sqlite3.Connection, app_id: int, similar: list[GameBrief]) -> None:
    for brief in similar:
        _upsert_brief(conn, brief, in_catalog=False)
    conn.execute("DELETE FROM similar_games WHERE app_id=?", (app_id,))
    conn.executemany(
        "INSERT OR IGNORE INTO similar_games VALUES (?, ?, ?)",
        [(app_id, b.app_id, pos) for pos, b in enumerate(similar, start=1) if b.app_id != app_id],
    )
    conn.execute("UPDATE games SET similar_fetched_at=? WHERE app_id=?", (now_iso(), app_id))


def save_leaderboards(conn: sqlite3.Connection, app_id: int, boards: list[tuple[str, str]]) -> None:
    conn.executemany(
        "INSERT INTO leaderboards (app_id, name, title) VALUES (?, ?, ?) "
        "ON CONFLICT(app_id, name) DO UPDATE SET title=excluded.title",
        [(app_id, name, title) for name, title in boards],
    )
    conn.execute("UPDATE games SET boards_fetched_at=? WHERE app_id=?", (now_iso(), app_id))


def save_leaderboard_entries(
    conn: sqlite3.Connection, app_id: int, board: str, entries: list[LeaderboardEntry]
) -> None:
    conn.executemany("INSERT OR IGNORE INTO players (nickname) VALUES (?)", [(e.nickname,) for e in entries])
    conn.execute("DELETE FROM leaderboard_entries WHERE app_id=? AND board_name=?", (app_id, board))
    conn.executemany(
        "INSERT OR REPLACE INTO leaderboard_entries VALUES (?, ?, ?, ?, ?)",
        [(app_id, board, e.nickname, e.rank, e.score) for e in entries],
    )
    conn.execute("UPDATE leaderboards SET fetched_at=? WHERE app_id=? AND name=?", (now_iso(), app_id, board))


def save_player(
    conn: sqlite3.Connection,
    nickname: str,
    profile: PlayerProfile,
    stat: PlayerStat,
    played: list[PlayedGame],
    reviews: list[PlayerReview],
) -> None:
    for g in played:
        ensure_game_stub(conn, g.app_id, g.slug, g.title)
    for r in reviews:
        ensure_game_stub(conn, r.app_id, str(r.app_id), r.title)
    conn.execute(
        "UPDATE players SET title=:title, gamer_level=:gamer_level, status_text=:status_text, "
        "has_custom_avatar=:has_custom_avatar, background_id=:background_id, frame_id=:frame_id, "
        "registered_at=:registered_at, registered_at_approx=:registered_at_approx, "
        "days_on_platform=:days_on_platform, games_played_count=:games_played_count, "
        "total_play_time_minutes=:total_play_time_minutes, play_streak_days=:play_streak_days, "
        "status='ok', fetched_at=:fetched_at WHERE nickname=:nickname",
        {
            **asdict(profile),
            **asdict(stat),
            "registered_at_approx": int(stat.registered_at_approx),
            "has_custom_avatar": int(profile.has_custom_avatar),
            "fetched_at": now_iso(),
            "nickname": nickname,
        },
    )
    conn.execute("DELETE FROM player_games WHERE nickname=?", (nickname,))
    conn.executemany(
        "INSERT OR REPLACE INTO player_games VALUES (?, ?, ?)",
        [(nickname, g.app_id, g.last_played_at) for g in played],
    )
    conn.execute("DELETE FROM player_reviews WHERE nickname=?", (nickname,))
    conn.executemany(
        "INSERT OR REPLACE INTO player_reviews VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(nickname, r.app_id, r.score, r.text, r.lang, r.created_at, r.changed_at) for r in reviews],
    )


def mark_player(conn: sqlite3.Connection, nickname: str, status: str) -> None:
    conn.execute("UPDATE players SET status=?, fetched_at=? WHERE nickname=?", (status, now_iso(), nickname))
