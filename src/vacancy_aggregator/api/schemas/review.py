"""The decisions queue API (spec 054 §5)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.api.schemas.feed_review import FeedReviewActionOut
from vacancy_aggregator.api.schemas.vacancies import VacancyItem

ReviewStatus = Literal["awaiting", "applied", "rejected", "all"]
ReviewDecision = Literal[
    "any", "delete", "hide", "high", "medium", "low", "metadata", "note", "none"
]
ReviewSort = Literal["published", "last_published", "first_seen", "match"]


class ReviewFilter(BaseModel):
    status: ReviewStatus = "awaiting"
    decision: ReviewDecision = "any"
    run_id: int | None = None


class ReviewQuery(ReviewFilter):
    sort: ReviewSort = "published"
    prio: bool = True
    order: Literal["desc", "asc"] = "desc"
    limit: int = Field(50, ge=1, le=100)
    offset: int = Field(0, ge=0)


class ReviewRunRef(BaseModel):
    id: int
    thread_id: int
    title: str


class ReviewItemOut(BaseModel):
    id: int
    run: ReviewRunRef
    position_id: int
    target_vacancy_id: int | None
    outcome: str
    decision_kind: str
    snapshot: dict[str, Any]
    notes: str
    priority: int | None
    decision: dict[str, Any] | None
    triage: dict[str, Any] | None = None
    state: str
    waiting_for: str | None
    waiting_ref: dict[str, Any] | None
    cv_variant_id: int | None
    adaptation_id: int | None
    generation_id: int | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    actions: list[FeedReviewActionOut] = Field(default_factory=list)
    # What the card shows now; the snapshot stays the basis of the decision.
    vacancy: VacancyItem | None = None
    tailor_allowed: bool = True


class ReviewSummaryOut(BaseModel):
    total: int = 0
    awaiting: int = 0
    applied: int = 0
    rejected: int = 0
    other: int = 0


class ReviewRunFacetOut(BaseModel):
    id: int
    thread_id: int
    title: str
    count: int


class ReviewFacetsOut(BaseModel):
    status: dict[str, int]
    decisions: dict[str, int]
    runs: list[ReviewRunFacetOut] = Field(default_factory=list)
    summary: ReviewSummaryOut
    pending: dict[str, int] = Field(default_factory=dict)
    total: int = 0


class ReviewActiveRunOut(BaseModel):
    id: int
    title: str
    status: str
    counts: dict[str, Any] = Field(default_factory=dict)


class ReviewListOut(BaseModel):
    items: list[ReviewItemOut]
    facets: ReviewFacetsOut
    total: int
    active_runs: list[ReviewActiveRunOut] = Field(default_factory=list)


class ReviewPatch(BaseModel):
    note: str | None = None
    priority: Literal[5, 3, 1] | None = None
    hide_reasons: list[str] | None = None
    target_vacancy_id: int | None = None
    cv_variant_id: int | None = None
    delete_exclude: bool | None = None

    def changed(self) -> set[str]:
        return self.model_fields_set


class ReviewActionIds(BaseModel):
    action_ids: list[int] = Field(default_factory=list)


class ReviewApplyIn(ReviewActionIds):
    """`action_ids` — one card; `filters` — «Применить отфильтрованные» (spec 054 §3.6)."""

    filters: ReviewFilter | None = None
    excluded_action_ids: list[int] = Field(default_factory=list)
    exclude: bool = True  # «Не исключать из повторного сбора» in the deletion dialog


class ReviewRejectIn(ReviewActionIds):
    filters: ReviewFilter | None = None
    item_ids: list[int] = Field(default_factory=list)


class ReviewApplyResult(BaseModel):
    action_id: int
    status: str
    error: str | None = None


class ReviewApplyOut(BaseModel):
    results: list[ReviewApplyResult]
