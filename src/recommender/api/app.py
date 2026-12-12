"""FastAPI-приложение демо-стенда: каталог, сессии, выдача карточек и ответы."""

from __future__ import annotations

import logging
import math
import secrets
import sqlite3
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from recommender.data import COLLECTIONS
from recommender.model import ARTIFACT_VERSION, Recommender

from .config import Settings
from .db import Database, ResultRecord, SessionRecord, effective_signals, utc_now
from .schemas import (
    AnswerCreate,
    AnswerResultSchema,
    CardSchema,
    ErrorResponse,
    GenreSchema,
    HealthResponse,
    ModelHealth,
    ModeStatsSchema,
    NextCardSchema,
    PlayResultCreate,
    PlayResultCreatedSchema,
    PlayResultSchema,
    ProfileMapSchema,
    ProfileSchema,
    ProfileStage,
    SessionCreate,
    SessionSchema,
    SessionStateSchema,
    ShownItemSchema,
    StatsSchema,
)

log = logging.getLogger(__name__)

_HTTP_ERROR_CODES = {
    400: "bad_request",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
}


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers


class SessionRateLimiter:
    """Ограничение частоты запросов на сессию (скользящее окно в памяти)."""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        if self.max_requests <= 0 or self.window_seconds <= 0:
            return
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if len(self._hits) > 10_000:
                stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._hits[k]
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.max_requests:
                retry_after = max(1, math.ceil(hits[0] + self.window_seconds - now))
                raise ApiError(
                    429,
                    "rate_limited",
                    "Слишком много запросов для этой сессии, попробуйте позже",
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)


def _card_from_recommender(rec: Recommender, app_id: int) -> CardSchema:
    row = rec.row.get(app_id)
    if row is None:
        raise ApiError(404, "not_found", f"Игра {app_id} не найдена")
    g = rec.games[row]
    raw_rating = g.get("rating")
    rating = None if raw_rating is None or not math.isfinite(float(raw_rating)) else float(raw_rating)
    return CardSchema(
        app_id=int(g["app_id"]),
        title=str(g["title"]),
        description=str(g["description"]),
        genres=[rec._genre_title.get(n, n) for n in g["genre_names"] if n not in COLLECTIONS],
        image=g["image"],
        play_url=str(g["play_url"]),
        developer_id=g.get("developer_id"),
        rating=rating,
        rating_count=int(g.get("rating_count") or 0),
    )


def _session_schema(record: SessionRecord) -> SessionSchema:
    return SessionSchema(
        session_id=UUID(record.session_id),
        mode=record.mode,  # type: ignore[arg-type]
        manual_mode=record.manual_mode,
        genres=record.genres,
        created_at=record.created_at,
    )


def _result_schema(record: ResultRecord) -> PlayResultSchema:
    return PlayResultSchema(
        id=record.id,
        session_id=UUID(record.session_id),
        app_id=record.app_id,
        liked=record.liked,
        played_seconds=record.played_seconds,
        note=record.note,
        mode=record.mode,  # type: ignore[arg-type]
        position=record.position,
        created_at=record.created_at,
    )


def _profile_stage(session: SessionRecord, liked_count: int) -> ProfileStage:
    if session.mode == "personal" and liked_count > 0:
        return "personal"
    if session.genres:
        return "genres"
    return "popular"


def _minimal_profile(
    session: SessionRecord,
    liked_count: int,
    disliked_count: int,
    shown_count: int,
) -> ProfileSchema:
    # В #36 заполняем базовые счетчики и стадию; срезы векторов добавляются в #38 после #43
    return ProfileSchema(
        stage=_profile_stage(session, liked_count),
        liked_count=liked_count,
        disliked_count=disliked_count,
        shown_count=shown_count,
        genres=[],
        closest_games=[],
        map=ProfileMapSchema(profile=None, liked=[], disliked=[]),
    )


def _profile_in_tx(conn: sqlite3.Connection, db: Database, session: SessionRecord) -> ProfileSchema:
    impressions = db.list_impressions(conn, session.session_id)
    answers = db.list_answers(conn, session.session_id)
    results = db.list_results(conn, session.session_id)
    liked_ids, disliked_ids = effective_signals(answers, results)
    return _minimal_profile(session, len(liked_ids), len(disliked_ids), len(impressions))


def _next_card_in_tx(
    conn: sqlite3.Connection,
    db: Database,
    rec: Recommender,
    session: SessionRecord,
) -> NextCardSchema:
    impressions = db.list_impressions(conn, session.session_id)
    answers = db.list_answers(conn, session.session_id)
    results = db.list_results(conn, session.session_id)

    answered_ids = {a.app_id for a in answers} | {r.app_id for r in results}
    if impressions and impressions[-1].app_id not in answered_ids:
        last = impressions[-1]
        return NextCardSchema(
            exhausted=False,
            position=last.position,
            card=_card_from_recommender(rec, last.app_id),
        )

    shown_ids = [imp.app_id for imp in impressions]
    liked_ids, disliked_ids = effective_signals(answers, results)
    cards = rec.next(
        liked=liked_ids,
        disliked=disliked_ids,
        genres=session.genres,
        shown=shown_ids,
        k=1,
        personal=(session.mode == "personal"),
    )
    if not cards:
        return NextCardSchema(exhausted=True)

    position = len(impressions) + 1
    app_id = cards[0].app_id
    db.insert_impression(conn, session.session_id, position, app_id)
    return NextCardSchema(
        exhausted=False,
        position=position,
        card=_card_from_recommender(rec, app_id),
    )


def _format_validation_message(exc: RequestValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
        msg = err.get("msg", "некорректное значение")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "Неверный запрос"


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(code=exc.code, message=exc.message).model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(code="validation_error", message=_format_validation_message(exc)).model_dump(),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_ERROR_CODES.get(exc.status_code, f"http_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else "Ошибка запроса"
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorResponse(code=code, message=message).model_dump(),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        log.exception("Необработанная ошибка API", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(code="internal_error", message="Внутренняя ошибка сервера").model_dump(),
        )


def _resolve_static_file(dist_dir: Path, rel_path: str) -> Path | None:
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return None
    dist_root = dist_dir.resolve()
    if rel_path:
        candidate = (dist_root / rel_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return candidate
    return index_file


def create_app(
    settings: Settings | None = None,
    *,
    recommender: Recommender | None = None,
    db: Database | None = None,
) -> FastAPI:
    initial_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active_settings = settings or Settings.from_env()
        app.state.settings = active_settings
        app.state.limiter = SessionRateLimiter(
            active_settings.rate_limit_requests,
            active_settings.rate_limit_window_seconds,
        )
        app.state.recommender = (
            recommender if recommender is not None else Recommender.load(active_settings.artifacts_dir)
        )
        owns_db = db is None
        app.state.db = db if db is not None else Database(active_settings.db_path)
        try:
            yield
        finally:
            if owns_db:
                app.state.db.close()

    app = FastAPI(
        title="«Во что сыграть дальше?» — API демо-стенда",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(initial_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    _register_exception_handlers(app)

    @app.get("/health", response_model=HealthResponse, tags=["Служебное"])
    def health() -> HealthResponse:
        rec: Recommender = app.state.recommender
        db_ok = app.state.db.ping()
        return HealthResponse(
            status="ok",
            model=ModelHealth(
                artifacts_version=int(rec.meta.get("version", ARTIFACT_VERSION)),
                built_at=str(rec.meta.get("built_at", "")),
                games=len(rec.games),
                ranker=rec.ranker is not None,
                sequence=rec.sequence is not None,
            ),
            db="ok" if db_ok else "error",
        )

    @app.get("/api/genres", response_model=list[GenreSchema], tags=["Каталог"])
    def list_genres() -> list[GenreSchema]:
        return [GenreSchema(**g) for g in app.state.recommender.onboarding_genres()]

    @app.get("/api/games/{app_id}", response_model=CardSchema, tags=["Каталог"])
    def get_game(app_id: int) -> CardSchema:
        return _card_from_recommender(app.state.recommender, app_id)

    @app.post("/api/sessions", response_model=SessionSchema, status_code=201, tags=["Сессия"])
    def create_session(payload: SessionCreate) -> SessionSchema:
        rec: Recommender = app.state.recommender
        known_genres = {g["name"] for g in rec.onboarding_genres()}
        unknown = [g for g in payload.genres if g not in known_genres]
        if unknown:
            raise ApiError(422, "invalid_genre", f"Неизвестные жанры: {', '.join(unknown)}")
        genres = list(dict.fromkeys(payload.genres))

        manual_mode = payload.mode is not None
        mode = payload.mode if payload.mode is not None else secrets.choice(("personal", "base"))
        session_id = str(uuid4())

        database: Database = app.state.db
        with database.transaction() as conn:
            record = database.create_session(conn, session_id, mode, manual_mode, genres)
        return _session_schema(record)

    @app.get("/api/sessions/{session_id}", response_model=SessionStateSchema, tags=["Сессия"])
    def get_session(session_id: UUID) -> SessionStateSchema:
        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            impressions = database.list_impressions(conn, sid)
            answers = database.list_answers(conn, sid)
            results = database.list_results(conn, sid)

        answer_by_app = {a.app_id: a.answer for a in answers}
        result_by_app = {r.app_id: r.liked for r in results}
        shown = [
            ShownItemSchema(
                position=imp.position,
                card=_card_from_recommender(rec, imp.app_id),
                answer=answer_by_app.get(imp.app_id),  # type: ignore[arg-type]
                result=result_by_app.get(imp.app_id),
            )
            for imp in impressions
        ]
        liked_ids, _ = effective_signals(answers, results)
        liked_cards = [_card_from_recommender(rec, app_id) for app_id in liked_ids if app_id in rec.row]
        return SessionStateSchema(
            session=_session_schema(record),
            shown=shown,
            liked=liked_cards,
        )

    @app.post(
        "/api/sessions/{session_id}/next",
        response_model=NextCardSchema,
        response_model_exclude_unset=True,
        tags=["Сессия"],
    )
    def next_card(session_id: UUID) -> NextCardSchema:
        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        app.state.limiter.check(sid)
        with database.transaction() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            return _next_card_in_tx(conn, database, rec, record)

    @app.post(
        "/api/sessions/{session_id}/answers",
        response_model=AnswerResultSchema,
        response_model_exclude_unset=True,
        tags=["Сессия"],
    )
    def answer_card(session_id: UUID, payload: AnswerCreate) -> AnswerResultSchema:
        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        app.state.limiter.check(sid)
        with database.transaction() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            if not database.has_impression(conn, sid, payload.app_id):
                raise ApiError(409, "not_shown", f"Игра {payload.app_id} не показывалась в этой сессии")

            database.upsert_answer(conn, sid, payload.app_id, payload.answer)
            next_item = _next_card_in_tx(conn, database, rec, record) if payload.next else None
            profile = _profile_in_tx(conn, database, record)

        if next_item is not None:
            return AnswerResultSchema(profile=profile, next=next_item)
        return AnswerResultSchema(profile=profile)

    @app.post(
        "/api/sessions/{session_id}/results",
        response_model=PlayResultCreatedSchema,
        status_code=201,
        tags=["Результаты"],
    )
    def create_result(session_id: UUID, payload: PlayResultCreate) -> PlayResultCreatedSchema:
        database: Database = app.state.db
        sid = str(session_id)
        app.state.limiter.check(sid)
        with database.transaction() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            if not database.has_impression(conn, sid, payload.app_id):
                raise ApiError(409, "not_shown", f"Игра {payload.app_id} не показывалась в этой сессии")

            saved = database.upsert_result(
                conn,
                sid,
                payload.app_id,
                payload.liked,
                payload.played_seconds,
                payload.note,
            )
            profile = _profile_in_tx(conn, database, record)

        return PlayResultCreatedSchema(result=_result_schema(saved), profile=profile)

    @app.get(
        "/api/sessions/{session_id}/results",
        response_model=list[PlayResultSchema],
        tags=["Результаты"],
    )
    def list_results(session_id: UUID) -> list[PlayResultSchema]:
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            rows = database.list_results(conn, sid, order_by="created")
        return [_result_schema(r) for r in rows]

    @app.get("/api/stats", response_model=StatsSchema, tags=["Результаты"])
    def get_stats() -> StatsSchema:
        database: Database = app.state.db
        with database.read() as conn:
            rows = database.live_stats(conn)
        return StatsSchema(
            modes=[
                ModeStatsSchema(
                    mode=r.mode,  # type: ignore[arg-type]
                    sessions=r.sessions,
                    cards=r.cards,
                    interesting_share=r.interesting_share,
                    results=r.results,
                    liked_share=r.liked_share,
                    median_played_seconds=r.median_played_seconds,
                )
                for r in rows
            ],
            updated_at=utc_now(),
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise ApiError(404, "not_found", "Маршрут не найден")
        dist_dir = app.state.settings.frontend_dist
        target = _resolve_static_file(dist_dir, full_path)
        if target is None:
            raise ApiError(404, "not_found", "Маршрут не найден")
        return FileResponse(target)

    return app


app = create_app()
