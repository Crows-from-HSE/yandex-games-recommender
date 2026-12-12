"""FastAPI-сервер демо-стенда: запуск `uv run --group serve uvicorn recommender.api:app`."""

from .app import ApiError, app, create_app
from .config import Settings
from .db import Database

__all__ = ["ApiError", "Database", "Settings", "app", "create_app"]
