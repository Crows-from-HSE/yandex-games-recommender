"""Pydantic-схемы запросов и ответов по контракту docs/openapi.yaml."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, field_validator

Mode = Literal["personal", "base"]
AnswerValue = Literal["interesting", "not_interesting"]
ProfileStage = Literal["popular", "genres", "personal"]
ExplanationBasis = Literal["history", "preferences", "genres", "popular", "quality"]
ReasonGroup = Literal["formula", "sequence", "liked", "disliked", "genres", "game", "session"]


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
    z: float | None = None  # третья ось 3D-карты (#57)


class ProfileMapPosition(BaseModel):
    x: float
    y: float
    z: float | None = None


class ProfileMapSchema(BaseModel):
    profile: ProfileMapPosition | None
    liked: list[MapPointSchema]
    disliked: list[MapPointSchema]


class ProfileKeywordSchema(BaseModel):
    word: str
    weight: float


class ProfileVectorSchema(BaseModel):
    content: list[float]
    cf: list[float]
    norm: float


class ProfileSchema(BaseModel):
    stage: ProfileStage
    liked_count: int
    disliked_count: int
    shown_count: int
    genres: list[ProfileGenreSchema]
    keywords: list[ProfileKeywordSchema] | None = None
    closest_games: list[SimilarGameSchema]
    map: ProfileMapSchema
    vector: ProfileVectorSchema | None = None


class SequenceInputItemSchema(BaseModel):
    app_id: int
    title: str


class ExplanationSequenceSchema(BaseModel):
    input: list[SequenceInputItemSchema]
    rank: int


class ExplanationScoresSchema(BaseModel):
    formula: float | None = None
    formula_rank: int | None = None
    sequence: float | None = None
    candidate_rank: int
    candidates: int
    ranker: float | None = None
    quality_bonus: float = 0.0
    diversity_penalty: float = 0.0
    final: float


class ExplanationReasonSchema(BaseModel):
    feature: str
    title: str
    group: ReasonGroup
    contribution: float


class ExplanationAlternativeSchema(BaseModel):
    app_id: int
    title: str
    final: float


class RankChangeAnswerSchema(BaseModel):
    app_id: int
    title: str
    answer: AnswerValue


class RankChangeSchema(BaseModel):
    before: int | None
    after: int
    answer: RankChangeAnswerSchema


class ExplanationSchema(BaseModel):
    app_id: int
    title: str
    position: int
    basis: ExplanationBasis
    summary: str
    similar_to: list[SimilarGameSchema]
    sequence: ExplanationSequenceSchema | None = None
    scores: ExplanationScoresSchema
    reasons: list[ExplanationReasonSchema]
    alternatives: list[ExplanationAlternativeSchema] = Field(default_factory=list)
    rank_change: RankChangeSchema | None = None


class GameMapPointSchema(BaseModel):
    app_id: int
    x: float
    y: float
    z: float | None = None
    genre: str | None = None


class GameMapSchema(BaseModel):
    version: str
    points: list[GameMapPointSchema]


class NextCardSchema(BaseModel):
    exhausted: bool
    position: int | None = None
    card: CardSchema | None = None
    explanation: ExplanationSchema | None = None
    profile: ProfileSchema | None = None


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


LaunchSource = Literal["window", "link"]


class SessionGenresUpdate(BaseModel):
    genres: list[str] = Field(default_factory=list, max_length=10)


class LaunchCreate(BaseModel):
    app_id: int
    source: LaunchSource = "window"

    @field_validator("app_id", mode="before")
    @classmethod
    def _reject_bool_app_id(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("app_id должен быть целым числом")
        return value


class LaunchSchema(BaseModel):
    id: int
    app_id: int
    source: LaunchSource
    created_at: str


class JournalEventSchema(BaseModel):
    at: str
    kind: Literal["impression", "answer", "result", "launch", "genres"]
    position: int | None = None
    app_id: int | None = None
    title: str | None = None
    answer: AnswerValue | None = None
    liked: bool | None = None
    played_seconds: int | None = None
    source: LaunchSource | None = None
    genres: list[str] | None = None
    replaced_app_id: int | None = None


class JournalSchema(BaseModel):
    session_id: UUID
    events: list[JournalEventSchema]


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
