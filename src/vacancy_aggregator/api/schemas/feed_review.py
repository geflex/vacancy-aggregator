"""Feed review API (spec 052 §5)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.api.schemas.vacancies import FeedQuery


class FeedReviewStart(BaseModel):
    filters: FeedQuery = Field(default_factory=FeedQuery)
    sort: Literal["published", "first_seen", "last_published", "relevance", "priority", "match"] = (
        "match"
    )
    order: Literal["desc", "asc"] = "desc"


class FeedReviewActionOut(BaseModel):
    id: int
    kind: str
    payload: dict[str, Any]
    before: dict[str, Any] | None
    status: str
    auto: bool
    error: str | None
    applied_at: datetime | None


class FeedReviewItemOut(BaseModel):
    id: int
    position_id: int
    target_vacancy_id: int | None
    target_reason: str
    snapshot: dict[str, Any]
    state: str
    waiting_for: str | None
    waiting_ref: dict[str, Any] | None
    triage: dict[str, Any] | None
    decision: dict[str, Any] | None
    cv_variant_id: int | None
    adaptation_id: int | None
    generation_id: int | None
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    created_at: datetime
    updated_at: datetime
    actions: list[FeedReviewActionOut] = Field(default_factory=list)


class FeedReviewItemDetail(FeedReviewItemOut):
    system_prompt: str | None
    context: dict[str, Any] | None


class FeedReviewRunOut(BaseModel):
    id: int
    thread_id: int
    command_id: str
    status: str
    filters: dict[str, Any]
    settings: dict[str, Any]
    model: dict[str, Any]
    counts: dict[str, Any]
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class FeedReviewStartOut(BaseModel):
    run: FeedReviewRunOut
    thread_id: int
    counts: dict[str, Any]
    limited: int
    skipped_reviewed: int
    skipped_pending: int = 0


class FeedReviewPatch(BaseModel):
    note: str | None = None
    priority: Literal[5, 3, 1] | None = None
    hide_reasons: list[str] | None = None
    target_vacancy_id: int | None = None
    cv_variant_id: int | None = None

    def changed(self) -> set[str]:
        return self.model_fields_set


class FeedReviewIds(BaseModel):
    action_ids: list[int] = Field(default_factory=list)


class FeedReviewApplyResult(BaseModel):
    action_id: int
    status: str
    error: str | None = None


class FeedReviewApplyOut(BaseModel):
    results: list[FeedReviewApplyResult]


class FeedReviewContinue(BaseModel):
    without_adaptation: bool = False
