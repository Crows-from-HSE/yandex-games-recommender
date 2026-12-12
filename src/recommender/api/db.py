"""SQLite-хранилище сессий, показов, ответов и результатов игр."""

from __future__ import annotations

import json
import sqlite3
import statistics
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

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

-- Журнал по ТЗ: кроме показов, ответов и результатов — переходы в игры и смены жанров
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('launch', 'genres')),
    app_id INTEGER,
    detail_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_session_time
    ON events(session_id, created_at);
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
    session_id: str
    app_id: int
    liked: bool
    played_seconds: int | None
    note: str | None
    mode: str
    position: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ModeStatsRecord:
    mode: str
    sessions: int
    cards: int
    interesting_share: float
    results: int
    liked_share: float
    median_played_seconds: float | None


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

    def update_genres(self, conn: sqlite3.Connection, session_id: str, genres: list[str]) -> None:
        conn.execute(
            "UPDATE sessions SET genres_json = ? WHERE session_id = ?",
            (json.dumps(genres, ensure_ascii=False), session_id),
        )

    def drop_pending_impression(self, conn: sqlite3.Connection, session_id: str) -> int | None:
        """Убрать последнюю карточку, если на неё не ответили и в неё не переходили: после смены жанров её
        подбирают заново. Возвращает app_id убранной карточки — он попадает в журнал."""
        last = conn.execute(
            "SELECT id, app_id FROM impressions WHERE session_id = ? ORDER BY position DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if last is None:
            return None
        answered = conn.execute(
            """
            SELECT 1 FROM answers WHERE session_id = ? AND app_id = ?
            UNION SELECT 1 FROM results WHERE session_id = ? AND app_id = ?
            UNION SELECT 1 FROM events WHERE session_id = ? AND app_id = ? AND kind = 'launch'
            """,
            (session_id, last["app_id"]) * 3,
        ).fetchone()
        if answered is not None:
            return None
        conn.execute("DELETE FROM impressions WHERE id = ?", (last["id"],))
        return int(last["app_id"])

    def insert_event(
        self, conn: sqlite3.Connection, session_id: str, kind: str, app_id: int | None, detail: dict | None
    ) -> dict:
        created_at = utc_now()
        cur = conn.execute(
            "INSERT INTO events (session_id, kind, app_id, detail_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, kind, app_id, None if detail is None else json.dumps(detail, ensure_ascii=False), created_at),
        )
        return {"id": int(cur.lastrowid), "kind": kind, "app_id": app_id, "detail": detail, "created_at": created_at}

    def journal(self, conn: sqlite3.Connection, session_id: str | None = None) -> list[dict]:
        """Журнал по ТЗ: показы, ответы, результаты игр, переходы в игры и смены жанров — по времени.

        session_id=None — все сессии (выгрузка для анализа).
        """
        where, args = ("WHERE session_id = ?", (session_id,)) if session_id else ("", ())
        queries = {
            "impression": "SELECT session_id, created_at AS at, position, app_id FROM impressions",
            "answer": "SELECT session_id, updated_at AS at, app_id, answer FROM answers",
            "result": "SELECT session_id, updated_at AS at, app_id, liked, played_seconds FROM results",
            "event": "SELECT session_id, created_at AS at, kind, app_id, detail_json FROM events",
        }
        rows: list[dict] = []
        for kind, sql in queries.items():
            for r in conn.execute(f"{sql} {where}", args):
                # sqlite3.Row при обходе отдаёт значения, а не ключи — поэтому keys(); у events свой kind
                event = {"kind": kind, **{k: r[k] for k in r.keys() if k != "detail_json"}}  # noqa: SIM118
                if kind == "result":
                    event["liked"] = bool(event["liked"])
                if kind == "event":
                    event.update(json.loads(r["detail_json"]) if r["detail_json"] else {})
                    if event["app_id"] is None:
                        del event["app_id"]
                rows.append(event)
        rows.sort(key=lambda e: (e["session_id"], e["at"]))
        return rows

    def delete_all_sessions(self, conn: sqlite3.Connection) -> int:
        """Обнулить живой тест: все сессии со всеми показами, ответами и результатами."""
        return conn.execute("DELETE FROM sessions").rowcount

    def delete_session(self, conn: sqlite3.Connection, session_id: str) -> bool:
        """Полный сброс профиля: сессия, показы, ответы и результаты (каскад по внешним ключам)."""
        return conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,)).rowcount > 0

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

    @staticmethod
    def _row_to_impression(row: sqlite3.Row) -> ImpressionRecord:
        return ImpressionRecord(
            position=int(row["position"]),
            app_id=int(row["app_id"]),
            explanation_json=row["explanation_json"],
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
        return [self._row_to_impression(r) for r in rows]

    def get_impression(self, conn: sqlite3.Connection, session_id: str, app_id: int) -> ImpressionRecord | None:
        row = conn.execute(
            """
            SELECT position, app_id, explanation_json, created_at
            FROM impressions
            WHERE session_id = ? AND app_id = ?
            """,
            (session_id, app_id),
        ).fetchone()
        return None if row is None else self._row_to_impression(row)

    def get_latest_impression(self, conn: sqlite3.Connection, session_id: str) -> ImpressionRecord | None:
        row = conn.execute(
            """
            SELECT position, app_id, explanation_json, created_at
            FROM impressions
            WHERE session_id = ?
            ORDER BY position DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        return None if row is None else self._row_to_impression(row)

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
        explanation_json: str | None = None,
    ) -> ImpressionRecord:
        created_at = utc_now()
        conn.execute(
            """
            INSERT INTO impressions (session_id, position, app_id, explanation_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, position, app_id, explanation_json, created_at),
        )
        return ImpressionRecord(
            position=position,
            app_id=app_id,
            explanation_json=explanation_json,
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

    def list_results(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        *,
        order_by: Literal["updated", "created"] = "updated",
    ) -> list[ResultRecord]:
        order_col = "r.created_at" if order_by == "created" else "r.updated_at"
        rows = conn.execute(
            f"""
            SELECT r.id, r.session_id, r.app_id, r.liked, r.played_seconds, r.note,
                   s.mode, i.position, r.created_at, r.updated_at
            FROM results r
            JOIN sessions s ON s.session_id = r.session_id
            JOIN impressions i ON i.session_id = r.session_id AND i.app_id = r.app_id
            WHERE r.session_id = ?
            ORDER BY {order_col} ASC, r.id ASC
            """,
            (session_id,),
        ).fetchall()
        return [self._row_to_result(r) for r in rows]

    def upsert_result(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        app_id: int,
        liked: bool,
        played_seconds: int | None,
        note: str | None,
    ) -> ResultRecord:
        now = utc_now()
        conn.execute(
            """
            INSERT INTO results (session_id, app_id, liked, played_seconds, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, app_id) DO UPDATE SET
                liked = excluded.liked,
                played_seconds = excluded.played_seconds,
                note = excluded.note,
                updated_at = excluded.updated_at
            """,
            (session_id, app_id, int(liked), played_seconds, note, now, now),
        )
        row = conn.execute(
            """
            SELECT r.id, r.session_id, r.app_id, r.liked, r.played_seconds, r.note,
                   s.mode, i.position, r.created_at, r.updated_at
            FROM results r
            JOIN sessions s ON s.session_id = r.session_id
            JOIN impressions i ON i.session_id = r.session_id AND i.app_id = r.app_id
            WHERE r.session_id = ? AND r.app_id = ?
            """,
            (session_id, app_id),
        ).fetchone()
        return self._row_to_result(row)

    @staticmethod
    def _row_to_result(row: sqlite3.Row) -> ResultRecord:
        return ResultRecord(
            id=int(row["id"]),
            session_id=row["session_id"],
            app_id=int(row["app_id"]),
            liked=bool(row["liked"]),
            played_seconds=row["played_seconds"],
            note=row["note"],
            mode=row["mode"],
            position=int(row["position"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def live_stats(self, conn: sqlite3.Connection) -> list[ModeStatsRecord]:
        """Сводка живого теста по режимам (только сессии со случайным режимом)."""
        out: list[ModeStatsRecord] = []
        for mode in ("personal", "base"):
            sessions = int(
                conn.execute(
                    "SELECT COUNT(*) FROM sessions WHERE mode = ? AND manual_mode = 0",
                    (mode,),
                ).fetchone()[0]
            )
            cards = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM impressions i
                    JOIN sessions s ON s.session_id = i.session_id
                    WHERE s.mode = ? AND s.manual_mode = 0
                    """,
                    (mode,),
                ).fetchone()[0]
            )
            ans_row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(CASE WHEN a.answer = 'interesting' THEN 1 ELSE 0 END), 0) AS interesting
                FROM answers a
                JOIN sessions s ON s.session_id = a.session_id
                WHERE s.mode = ? AND s.manual_mode = 0
                """,
                (mode,),
            ).fetchone()
            total_answers = int(ans_row["total"])
            interesting_share = round(int(ans_row["interesting"]) / total_answers, 4) if total_answers else 0.0

            res_rows = conn.execute(
                """
                SELECT r.liked, r.played_seconds
                FROM results r
                JOIN sessions s ON s.session_id = r.session_id
                WHERE s.mode = ? AND s.manual_mode = 0
                """,
                (mode,),
            ).fetchall()
            total_results = len(res_rows)
            liked_count = sum(1 for r in res_rows if r["liked"])
            liked_share = round(liked_count / total_results, 4) if total_results else 0.0
            seconds = [int(r["played_seconds"]) for r in res_rows if r["played_seconds"] is not None]
            median_seconds = float(statistics.median(seconds)) if seconds else None

            out.append(
                ModeStatsRecord(
                    mode=mode,
                    sessions=sessions,
                    cards=cards,
                    interesting_share=interesting_share,
                    results=total_results,
                    liked_share=liked_share,
                    median_played_seconds=median_seconds,
                )
            )
        return out

    def export_results(self, conn: sqlite3.Connection) -> list[dict[str, object]]:
        """Обезличенная выгрузка результатов игр для анализа (без свободного текста note)."""
        rows = conn.execute(
            """
            SELECT r.id AS result_id,
                   r.session_id,
                   s.mode,
                   s.manual_mode,
                   s.genres_json,
                   i.position,
                   r.app_id,
                   a.answer,
                   r.liked,
                   r.played_seconds,
                   r.created_at,
                   r.updated_at
            FROM results r
            JOIN sessions s ON s.session_id = r.session_id
            JOIN impressions i ON i.session_id = r.session_id AND i.app_id = r.app_id
            LEFT JOIN answers a ON a.session_id = r.session_id AND a.app_id = r.app_id
            ORDER BY r.created_at ASC, r.id ASC
            """
        ).fetchall()
        return [
            {
                "result_id": int(r["result_id"]),
                "session_id": r["session_id"],
                "mode": r["mode"],
                "manual_mode": int(r["manual_mode"]),
                "genres": ";".join(json.loads(r["genres_json"])),
                "position": int(r["position"]),
                "app_id": int(r["app_id"]),
                "answer": r["answer"] or "",
                "liked": int(r["liked"]),
                "played_seconds": "" if r["played_seconds"] is None else int(r["played_seconds"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def backup_to(self, dest: Path | str) -> None:
        """Онлайн-бэкап SQLite (безопасен при активном WAL)."""
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            dst = sqlite3.connect(str(dest_path))
            try:
                self._conn.backup(dst)
            finally:
                dst.close()
