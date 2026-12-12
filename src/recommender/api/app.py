"""FastAPI-приложение демо-стенда: каталог, сессии, выдача карточек и ответы."""

from __future__ import annotations

import hashlib
import json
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
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, Query, Request, Response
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
    ExplanationSchema,
    GameMapSchema,
    GenreSchema,
    HealthResponse,
    JournalEventSchema,
    JournalSchema,
    LaunchCreate,
    LaunchSchema,
    ModelHealth,
    ModeStatsSchema,
    NextCardSchema,
    PlayResultCreate,
    PlayResultCreatedSchema,
    PlayResultSchema,
    ProfileSchema,
    SessionCreate,
    SessionGenresUpdate,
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


def _profile_schema(
    rec: Recommender,
    session: SessionRecord,
    liked_ids: list[int],
    disliked_ids: list[int],
    shown_ids: list[int],
    *,
    include_vector: bool = False,
) -> ProfileSchema:
    view = rec.profile_view(
        liked=liked_ids,
        disliked=disliked_ids,
        genres=session.genres,
        shown=shown_ids,
        personal=(session.mode == "personal"),
        include_vector=include_vector,
    )
    return ProfileSchema.model_validate(view)


def _profile_in_tx(
    conn: sqlite3.Connection,
    db: Database,
    rec: Recommender,
    session: SessionRecord,
    *,
    include_vector: bool = False,
) -> ProfileSchema:
    impressions = db.list_impressions(conn, session.session_id)
    answers = db.list_answers(conn, session.session_id)
    results = db.list_results(conn, session.session_id)
    shown_ids = [imp.app_id for imp in impressions]
    liked_ids, disliked_ids = effective_signals(answers, results)
    return _profile_schema(
        rec,
        session,
        liked_ids,
        disliked_ids,
        shown_ids,
        include_vector=include_vector,
    )


def _next_card_in_tx(
    conn: sqlite3.Connection,
    db: Database,
    rec: Recommender,
    session: SessionRecord,
) -> tuple[NextCardSchema, ProfileSchema]:
    impressions = db.list_impressions(conn, session.session_id)
    answers = db.list_answers(conn, session.session_id)
    results = db.list_results(conn, session.session_id)

    shown_ids = [imp.app_id for imp in impressions]
    liked_ids, disliked_ids = effective_signals(answers, results)
    answered_ids = {a.app_id for a in answers} | {r.app_id for r in results}
    if impressions and impressions[-1].app_id not in answered_ids and impressions[-1].app_id in rec.row:
        last = impressions[-1]
        profile = _profile_schema(rec, session, liked_ids, disliked_ids, shown_ids)
        kwargs: dict[str, object] = {
            "exhausted": False,
            "position": last.position,
            "card": _card_from_recommender(rec, last.app_id),
            "profile": profile,
        }
        if last.explanation_json is not None:
            kwargs["explanation"] = ExplanationSchema.model_validate(json.loads(last.explanation_json))
        return NextCardSchema(**kwargs), profile

    picked = rec.recommend(
        liked=liked_ids,
        disliked=disliked_ids,
        genres=session.genres,
        shown=shown_ids,
        personal=(session.mode == "personal"),
    )
    if picked is None:
        profile = _profile_schema(rec, session, liked_ids, disliked_ids, shown_ids)
        return NextCardSchema(exhausted=True, profile=profile), profile

    card, raw_explanation = picked
    position = len(impressions) + 1
    raw_explanation["position"] = position
    db.insert_impression(
        conn,
        session.session_id,
        position,
        card.app_id,
        explanation_json=json.dumps(raw_explanation, ensure_ascii=False),
    )
    explanation = ExplanationSchema.model_validate(raw_explanation)
    profile = _profile_schema(rec, session, liked_ids, disliked_ids, [*shown_ids, card.app_id])
    return (
        NextCardSchema(
            exhausted=False,
            position=position,
            card=_card_from_recommender(rec, card.app_id),
            explanation=explanation,
            profile=profile,
        ),
        profile,
    )


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    target = etag.removeprefix("W/").strip()
    for part in header.split(","):
        token = part.strip()
        if token == "*" or token.removeprefix("W/").strip() == target:
            return True
    return False


def _model_version(rec: Recommender) -> str:
    return str(rec.meta.get("built_at") or f"v{rec.meta.get('version', ARTIFACT_VERSION)}")


def _map_tag(rec: Recommender) -> str:
    """Версия карты для ETag: дата сборки и отпечаток самой карты. За один день модель могут собрать
    несколько раз, и у новой сборки другие координаты — по одной дате браузер отдал бы старую карту."""
    digest = hashlib.sha1(str(len(rec.games)).encode())
    if rec.map_components is not None:
        digest.update(rec.map_mean.tobytes())
        digest.update(rec.map_components.tobytes())
    return f"{_model_version(rec)}-{digest.hexdigest()[:12]}"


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
        app.state.full_map = None
        app.state.map_tag = None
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

    @app.get(
        "/api/map",
        response_model=GameMapSchema,
        response_model_exclude_unset=True,
        tags=["Каталог"],
    )
    def get_map(
        request: Request,
        response: Response,
        sample: Annotated[int | None, Query(ge=100, le=20000)] = None,
    ) -> GameMapSchema | Response:
        rec: Recommender = app.state.recommender
        version = _model_version(rec)
        if app.state.map_tag is None:
            app.state.map_tag = _map_tag(rec)
        etag = f'"{app.state.map_tag}"' if sample is None else f'"{app.state.map_tag}-s{sample}"'
        headers = {"ETag": etag, "Cache-Control": "public, max-age=3600"}
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)

        response.headers.update(headers)
        if sample is None:
            if app.state.full_map is None:
                app.state.full_map = GameMapSchema.model_validate({"version": version, "points": rec.game_map()})
            return app.state.full_map
        return GameMapSchema.model_validate({"version": version, "points": rec.game_map(sample=sample)})

    @app.post("/api/sessions", response_model=SessionSchema, status_code=201, tags=["Сессия"])
    def create_session(payload: SessionCreate) -> SessionSchema:
        rec: Recommender = app.state.recommender
        known_genres = {g["name"] for g in rec.onboarding_genres()}
        unknown = [g for g in payload.genres if g not in known_genres]
        if unknown:
            raise ApiError(422, "invalid_genre", f"Неизвестные жанры: {', '.join(unknown)}")
        genres = list(dict.fromkeys(payload.genres))

        manual_mode = payload.mode is not None
        default = app.state.settings.session_mode
        if payload.mode is not None:
            mode = payload.mode
        else:
            mode = secrets.choice(("personal", "base")) if default == "random" else default
        session_id = str(uuid4())

        database: Database = app.state.db
        with database.transaction() as conn:
            record = database.create_session(conn, session_id, mode, manual_mode, genres)
        return _session_schema(record)

    @app.delete("/api/sessions/{session_id}", status_code=204, tags=["Сессия"])
    def delete_session(session_id: UUID) -> Response:
        """Полный сброс профиля: сессия со всеми показами, ответами и результатами; сводка — без неё."""
        database: Database = app.state.db
        sid = str(session_id)
        with database.transaction() as conn:
            if not database.delete_session(conn, sid):
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
        return Response(status_code=204)

    @app.patch("/api/sessions/{session_id}", response_model=SessionSchema, tags=["Сессия"])
    def change_genres(session_id: UUID, payload: SessionGenresUpdate) -> SessionSchema:
        """Смена жанров без сброса: ответы и результаты остаются, неотвеченная карточка подбирается заново."""
        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        app.state.limiter.check(sid)
        known_genres = {g["name"] for g in rec.onboarding_genres()}
        unknown = [g for g in payload.genres if g not in known_genres]
        if unknown:
            raise ApiError(422, "invalid_genre", f"Неизвестные жанры: {', '.join(unknown)}")
        genres = list(dict.fromkeys(payload.genres))
        with database.transaction() as conn:
            if database.get_session(conn, sid) is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            database.update_genres(conn, sid, genres)
            replaced = database.drop_pending_impression(conn, sid)
            detail = {"genres": genres} if replaced is None else {"genres": genres, "replaced_app_id": replaced}
            database.insert_event(conn, sid, "genres", None, detail)
            record = database.get_session(conn, sid)
        return _session_schema(record)

    @app.post("/api/sessions/{session_id}/launches", response_model=LaunchSchema, status_code=201, tags=["Результаты"])
    def create_launch(session_id: UUID, payload: LaunchCreate) -> LaunchSchema:
        """Переход в игру (журнал по ТЗ): «Играть» в окне стенда или ссылка на Яндекс Игры."""
        database: Database = app.state.db
        sid = str(session_id)
        app.state.limiter.check(sid)
        with database.transaction() as conn:
            if database.get_session(conn, sid) is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            if not database.has_impression(conn, sid, payload.app_id):
                raise ApiError(409, "not_shown", f"Игра {payload.app_id} не показывалась в этой сессии")
            event = database.insert_event(conn, sid, "launch", payload.app_id, {"source": payload.source})
        return LaunchSchema(
            id=event["id"], app_id=payload.app_id, source=payload.source, created_at=event["created_at"]
        )

    @app.get(
        "/api/sessions/{session_id}/journal",
        response_model=JournalSchema,
        response_model_exclude_none=True,
        tags=["Результаты"],
    )
    def get_journal(session_id: UUID) -> JournalSchema:
        """Журнал сессии по ТЗ: показы, ответы, результаты игр, переходы в игры и смены жанров."""
        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            if database.get_session(conn, sid) is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            rows = database.journal(conn, sid)
        events = []
        for row in rows:
            app_id = row.get("app_id")
            title = rec.games[rec.row[app_id]]["title"] if app_id in rec.row else None
            fields = {k: v for k, v in row.items() if k != "session_id"}
            events.append(JournalEventSchema(**fields, title=title))
        return JournalSchema(session_id=session_id, events=events)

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
            if imp.app_id in rec.row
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
            next_item, _ = _next_card_in_tx(conn, database, rec, record)
            return next_item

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
            if payload.next:
                next_item, profile = _next_card_in_tx(conn, database, rec, record)
                return AnswerResultSchema(profile=profile, next=next_item)
            profile = _profile_in_tx(conn, database, rec, record)
            return AnswerResultSchema(profile=profile)

    @app.post(
        "/api/sessions/{session_id}/results",
        response_model=PlayResultCreatedSchema,
        response_model_exclude_unset=True,
        status_code=201,
        tags=["Результаты"],
    )
    def create_result(session_id: UUID, payload: PlayResultCreate) -> PlayResultCreatedSchema:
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

            saved = database.upsert_result(
                conn,
                sid,
                payload.app_id,
                payload.liked,
                payload.played_seconds,
                payload.note,
            )
            profile = _profile_in_tx(conn, database, rec, record)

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

    @app.get(
        "/api/sessions/{session_id}/profile",
        response_model=ProfileSchema,
        response_model_exclude_unset=True,
        tags=["Профиль и объяснения"],
    )
    def get_profile(
        session_id: UUID,
        include: Annotated[list[str] | None, Query()] = None,
    ) -> ProfileSchema:
        tokens = [tok.strip() for raw in (include or ()) for tok in raw.split(",") if tok.strip()]
        invalid = [tok for tok in tokens if tok != "vector"]
        if invalid:
            raise ApiError(422, "validation_error", f"Неизвестное значение include: {', '.join(invalid)}")
        include_vector = "vector" in tokens

        rec: Recommender = app.state.recommender
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            return _profile_in_tx(conn, database, rec, record, include_vector=include_vector)

    @app.get(
        "/api/sessions/{session_id}/explanations/latest",
        response_model=ExplanationSchema,
        response_model_exclude_unset=True,
        tags=["Профиль и объяснения"],
    )
    def get_latest_explanation(session_id: UUID) -> ExplanationSchema:
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            imp = database.get_latest_impression(conn, sid)
        if imp is None or imp.explanation_json is None:
            raise ApiError(404, "not_found", "Для этой сессии ещё нет объяснений")
        return ExplanationSchema.model_validate(json.loads(imp.explanation_json))

    @app.get(
        "/api/sessions/{session_id}/explanations/{app_id}",
        response_model=ExplanationSchema,
        response_model_exclude_unset=True,
        tags=["Профиль и объяснения"],
    )
    def get_explanation(session_id: UUID, app_id: int) -> ExplanationSchema:
        database: Database = app.state.db
        sid = str(session_id)
        with database.read() as conn:
            record = database.get_session(conn, sid)
            if record is None:
                raise ApiError(404, "not_found", f"Сессия {sid} не найдена")
            imp = database.get_impression(conn, sid, app_id)
        if imp is None or imp.explanation_json is None:
            raise ApiError(404, "not_found", f"Объяснение для игры {app_id} не найдено")
        return ExplanationSchema.model_validate(json.loads(imp.explanation_json))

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
