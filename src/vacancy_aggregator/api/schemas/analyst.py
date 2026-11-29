"""The analyst (spec 025 §7.3)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AnalystCommandRef(BaseModel):
    id: str
    title: str


class AnalystStatus(BaseModel):
    available: bool
    reason: str | None  # what to set up when it is not
    commands: list[AnalystCommandRef]
    default_command: str | None


class AnalystAsk(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    command_id: str | None = None


class AnalystRunSummary(BaseModel):
    id: int
    created_at: datetime
    question: str
    command_id: str | None
    preset_id: str | None = None
    model: str
    status: str
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int | None
    wrong: bool


class AnalystRunOut(AnalystRunSummary):
    provider_id: str
    params: dict[str, Any]
    prompts: dict[str, Any]
    attempts: list[Any]
    lookups: list[Any]
    sql: str | None
    answer: str
    result: dict[str, Any] | None
    error: str | None
    tokens: dict[str, Any]
    wrong_comment: str


class AnalystRunsPage(BaseModel):
    items: list[AnalystRunSummary]
    next_before: int | None


class AnalystRunPatch(BaseModel):
    wrong: bool
    comment: str = ""
