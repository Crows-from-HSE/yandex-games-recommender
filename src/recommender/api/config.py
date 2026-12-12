"""Настройки API демо-стенда из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
)


def _parse_origins(raw: str | None, extra: tuple[str | None, ...]) -> tuple[str, ...]:
    items = [o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip()]
    if not items:
        items = list(DEFAULT_CORS_ORIGINS)
    items.extend(cleaned for url in extra if url and (cleaned := url.strip().rstrip("/")))
    return tuple(dict.fromkeys(items))


@dataclass(frozen=True)
class Settings:
    artifacts_dir: Path = Path("artifacts")
    db_path: Path = Path("data/app.sqlite3")
    frontend_dist: Path = Path("frontend/dist")
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    rate_limit_requests: int = 120
    rate_limit_window_seconds: float = 60.0

    @classmethod
    def from_env(cls) -> Settings:
        artifacts_dir = Path(os.environ.get("ARTIFACTS_DIR", "artifacts"))
        db_raw = os.environ.get("DB_PATH") or os.environ.get("DATABASE_PATH") or "data/app.sqlite3"
        frontend_dist = Path(os.environ.get("FRONTEND_DIST", "frontend/dist"))
        cors_origins = _parse_origins(
            os.environ.get("CORS_ORIGINS"),
            (os.environ.get("DEMO_URL"), os.environ.get("PUBLIC_BASE_URL"), os.environ.get("FRONTEND_URL")),
        )
        rate_limit_requests = int(os.environ.get("RATE_LIMIT_REQUESTS", "120"))
        rate_limit_window_seconds = float(os.environ.get("RATE_LIMIT_WINDOW_SECONDS", "60"))
        return cls(
            artifacts_dir=artifacts_dir,
            db_path=Path(db_raw),
            frontend_dist=frontend_dist,
            cors_origins=cors_origins,
            rate_limit_requests=rate_limit_requests,
            rate_limit_window_seconds=rate_limit_window_seconds,
        )
