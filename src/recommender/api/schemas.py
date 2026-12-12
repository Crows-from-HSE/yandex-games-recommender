"""Pydantic-схемы запросов и ответов по контракту docs/openapi.yaml."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, field_validator

Mode = Literal["personal", "base"]
AnswerValue = Literal["interesting", "not_interesting"]
ProfileStage = Literal["popular", "genres", "personal"]


class ErrorResponse(BaseModel):
    code: str
    message: str


class ModelHealth(BaseModel):
    artifacts_version: int
    built_at: str
    games: int
    ranker: bool
    sequence: bool


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    model: ModelHealth
    db: Literal["ok", "error"]


class GenreSchema(BaseModel):
    name: str
    title: str
    games: int


class CardSchema(BaseModel):
    app_id: int
    title: str
    description: str
    genres: list[str]
    image: str | None
    play_url: str
    developer_id: int | None
    rating: float | None
    rating_count: int


class SessionCreate(BaseModel):
    genres: list[str] = Field(default_factory=list, max_length=10)
    mode: Mode | None = None


class SessionSchema(BaseModel):
    session_id: UUID
    mode: Mode
    manual_mode: bool
    genres: list[str]
    created_at: str


class ShownItemSchema(BaseModel):
    position: int
    card: CardSchema
    answer: AnswerValue | None
    result: bool | None


class SessionStateSchema(BaseModel):
    session: SessionSchema
    shown: list[ShownItemSchema]
    liked: list[CardSchema]


class ProfileGenreSchema(BaseModel):
    name: str
    title: str
    affinity: float
    liked: int = 0
    disliked: int = 0


class SimilarGameSchema(BaseModel):
    app_id: int
    title: str
    similarity: float
    via: Literal["hybrid", "content", "cf"] | None = None


class MapPointSchema(BaseModel):
    app_id: int
    title: str
    x: float
    y: float


class ProfileMapPosition(BaseModel):
    x: float
    y: float


class ProfileMapSchema(BaseModel):
    profile: ProfileMapPosition | None
    liked: list[MapPointSchema]
    disliked: list[MapPointSchema]


class ProfileSchema(BaseModel):
    stage: ProfileStage
    liked_count: int
    disliked_count: int
    shown_count: int
    genres: list[ProfileGenreSchema]
    closest_games: list[SimilarGameSchema]
    map: ProfileMapSchema


class NextCardSchema(BaseModel):
    exhausted: bool
    position: int | None = None
    card: CardSchema | None = None


class AnswerCreate(BaseModel):
    app_id: int
    answer: AnswerValue
    next: bool = True

    @field_validator("app_id", mode="before")
    @classmethod
    def _reject_bool_app_id(cls, value: object) -> object:
        # В Python bool — подкласс int, не пропускаем true/false как app_id
        if isinstance(value, bool):
            raise ValueError("app_id должен быть целым числом")
        return value


class AnswerResultSchema(BaseModel):
    profile: ProfileSchema
    next: NextCardSchema | None = None


class PlayResultCreate(BaseModel):
    app_id: int
    liked: StrictBool
    played_seconds: int | None = Field(default=None, ge=0, le=86400)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("app_id", "played_seconds", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("ожидается целое число")
        return value


class PlayResultSchema(BaseModel):
    id: int
    session_id: UUID
    app_id: int
    liked: bool
    played_seconds: int | None
    note: str | None
    mode: Mode
    position: int
    created_at: str


class PlayResultCreatedSchema(BaseModel):
    result: PlayResultSchema
    profile: ProfileSchema


class ModeStatsSchema(BaseModel):
    mode: Mode
    sessions: int
    cards: int
    interesting_share: float
    results: int
    liked_share: float
    median_played_seconds: float | None


class StatsSchema(BaseModel):
    modes: list[ModeStatsSchema]
    updated_at: str
