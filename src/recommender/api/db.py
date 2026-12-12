"""SQLite-хранилище сессий, показов, ответов и результатов игр."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('personal', 'base')),
    manual_mode INTEGER NOT NULL CHECK (manual_mode IN (0, 1)),
    genres_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS impressions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position >= 1),
    app_id INTEGER NOT NULL,
    explanation_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (session_id, position),
    UNIQUE (session_id, app_id)
);

CREATE INDEX IF NOT EXISTS idx_impressions_session_pos
    ON impressions(session_id, position);

CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    app_id INTEGER NOT NULL,
    answer TEXT NOT NULL CHECK (answer IN ('interesting', 'not_interesting')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, app_id)
);

CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    app_id INTEGER NOT NULL,
    liked INTEGER NOT NULL CHECK (liked IN (0, 1)),
    played_seconds INTEGER CHECK (played_seconds IS NULL OR (played_seconds >= 0 AND played_seconds <= 86400)),
    note TEXT CHECK (note IS NULL OR length(note) <= 500),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, app_id)
);

CREATE INDEX IF NOT EXISTS idx_results_session_time
    ON results(session_id, created_at);
"""


def utc_now() -> str:
    # Всегда с микросекундами: ответы сортируются по строке времени, а без дробной части
    # «…:01Z» оказалась бы позже «…:01.000500Z».
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    mode: str
    manual_mode: bool
    genres: list[str]
    created_at: str


@dataclass(frozen=True)
class ImpressionRecord:
    position: int
    app_id: int
    explanation_json: str | None
    created_at: str


@dataclass(frozen=True)
class AnswerRecord:
    seq: int
    app_id: int
    answer: str
    updated_at: str


@dataclass(frozen=True)
class ResultRecord:
    id: int
    app_id: int
    liked: bool
    updated_at: str


def effective_signals(
    answers: list[AnswerRecord],
    results: list[ResultRecord],
) -> tuple[list[int], list[int]]:
    """Итоговые списки понравившихся и отклоненных игр в хронологическом порядке.

    Результат после игры перекрывает ответ на карточку той же игры.
    """
    merged: dict[int, tuple[bool, str, int]] = {}
    for ans in answers:
        merged[ans.app_id] = (ans.answer == "interesting", ans.updated_at, ans.seq)
    for res in results:
        merged[res.app_id] = (res.liked, res.updated_at, res.id)

    ordered = sorted(merged.items(), key=lambda item: (item[1][1], item[1][2]))
    liked = [app_id for app_id, (is_liked, _, _) in ordered if is_liked]
    disliked = [app_id for app_id, (is_liked, _, _) in ordered if not is_liked]
    return liked, disliked


class Database:
    """Один писатель с сериализацией транзакций поверх SQLite WAL."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None — управляем BEGIN IMMEDIATE / COMMIT / ROLLBACK явно
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._configure()

    def _configure(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA busy_timeout = 5000;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
            self._conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def ping(self) -> bool:
        try:
            with self.read() as conn:
                return conn.execute("SELECT 1").fetchone() is not None
        except sqlite3.Error:
            return False

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def create_session(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        mode: str,
        manual_mode: bool,
        genres: list[str],
    ) -> SessionRecord:
        created_at = utc_now()
        conn.execute(
            """
            INSERT INTO sessions (session_id, mode, manual_mode, genres_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, mode, int(manual_mode), json.dumps(genres, ensure_ascii=False), created_at),
        )
        return SessionRecord(
            session_id=session_id,
            mode=mode,
            manual_mode=manual_mode,
            genres=list(genres),
            created_at=created_at,
        )

    def get_session(self, conn: sqlite3.Connection, session_id: str) -> SessionRecord | None:
        row = conn.execute(
            """
            SELECT session_id, mode, manual_mode, genres_json, created_at
            FROM sessions
            WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return SessionRecord(
            session_id=row["session_id"],
            mode=row["mode"],
            manual_mode=bool(row["manual_mode"]),
            genres=json.loads(row["genres_json"]),
            created_at=row["created_at"],
        )

    def list_impressions(self, conn: sqlite3.Connection, session_id: str) -> list[ImpressionRecord]:
        rows = conn.execute(
            """
            SELECT position, app_id, explanation_json, created_at
            FROM impressions
            WHERE session_id = ?
            ORDER BY position ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            ImpressionRecord(
                position=int(r["position"]),
                app_id=int(r["app_id"]),
                explanation_json=r["explanation_json"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def has_impression(self, conn: sqlite3.Connection, session_id: str, app_id: int) -> bool:
        row = conn.execute(
            """
            SELECT 1 FROM impressions
            WHERE session_id = ? AND app_id = ?
            """,
            (session_id, app_id),
        ).fetchone()
        return row is not None

    def insert_impression(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        position: int,
        app_id: int,
    ) -> ImpressionRecord:
        created_at = utc_now()
        conn.execute(
            """
            INSERT INTO impressions (session_id, position, app_id, explanation_json, created_at)
            VALUES (?, ?, ?, NULL, ?)
            """,
            (session_id, position, app_id, created_at),
        )
        return ImpressionRecord(
            position=position,
            app_id=app_id,
            explanation_json=None,
            created_at=created_at,
        )

    def list_answers(self, conn: sqlite3.Connection, session_id: str) -> list[AnswerRecord]:
        rows = conn.execute(
            """
            SELECT id, app_id, answer, updated_at
            FROM answers
            WHERE session_id = ?
            ORDER BY updated_at ASC, id ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            AnswerRecord(
                seq=int(r["id"]),
                app_id=int(r["app_id"]),
                answer=r["answer"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def upsert_answer(self, conn: sqlite3.Connection, session_id: str, app_id: int, answer: str) -> None:
        now = utc_now()
        conn.execute(
            """
            INSERT INTO answers (session_id, app_id, answer, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (session_id, app_id) DO UPDATE SET
                answer = excluded.answer,
                updated_at = excluded.updated_at
            """,
            (session_id, app_id, answer, now, now),
        )

    def list_results(self, conn: sqlite3.Connection, session_id: str) -> list[ResultRecord]:
        rows = conn.execute(
            """
            SELECT id, app_id, liked, updated_at
            FROM results
            WHERE session_id = ?
            ORDER BY updated_at ASC, id ASC
            """,
            (session_id,),
        ).fetchall()
        return [
            ResultRecord(
                id=int(r["id"]),
                app_id=int(r["app_id"]),
                liked=bool(r["liked"]),
                updated_at=r["updated_at"],
            )
            for r in rows
        ]
