"""The feed, vacancies, links and bulk actions (spec 001 §5.3, §8; 004; 023)."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.config.models import HideReason
from vacancy_aggregator.cv.match import Match
from vacancy_aggregator.domain.feed import (
    ConfirmedField,
    ExcludeField,
    FeedFilters,
    MissingField,
    StrictField,
)

_ROUTE_RESOLVED = {"extra", "expired_on", "rank_by", "rank_document"}


class FeedQuery(BaseModel):
    """Feed filters as query parameters (spec §8.2). `extra` items are `key:value`."""

    source_id: str | None = None
    platform: str | None = None
    dedup: bool | None = None
    q: str | None = None
    q_in: Literal["title", "text"] | None = None  # where `q` searches; none — everywhere (B73)
    company: list[int] = []  # company ids (spec 021 §4.1)
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    place: list[str] = []  # nodes of the places registry (spec 022 §4.1)
    work_format: list[str] = []
    employment: list[str] = []
    seniority: list[str] = []
    english_min: str | None = None
    language: list[str] = []  # of the text (spec 030 §6.2)
    experience_min: float | None = None
    experience_max: float | None = None
    specialization: list[str] = []
    skills: list[str] = []
    tags: list[str] = []
    has_contacts: bool | None = None
    priority: list[int] = []
    has_application: bool | None = None
    applied_to_company: bool | None = None
    stage: list[str] = []
    outcome: list[str] = []  # "none": no outcome yet
    published_from: datetime | None = None
    published_to: datetime | None = None
    only_overrides: bool = False
    edited: bool = False  # spec 028 §4.2
    linked: bool | Literal["pending"] | None = None
    missing: list[MissingField | Literal["match"]] = []  # "match": no score (spec 011 §6.7)
    strict: list[StrictField] = []
    exclude: list[ExcludeField] = []
    confirmed: list[ConfirmedField] = []
    # Spec 029 §6.1: `show_hidden=true` of old links and saved filters means `visibility=all`.
    visibility: Literal["visible", "hidden", "all"] = "visible"
    show_hidden: bool | None = None
    returned: bool = False
    hidden_auto: bool = False  # spec 030 §7
    notes: Literal["has", "none"] | None = None
    hide_reasons: list[HideReason] = []
    show_archived: bool = True
    show_outcome: bool = True  # false — without positions whose application has an outcome
    extra: list[str] = []
    expired_on: date | None = None  # positions expired that day (spec 014 §5.2)
    match_min: int | None = Field(None, ge=0, le=100)  # the skill match range (spec 011 §6.7)
    match_max: int | None = Field(None, ge=0, le=100)
    rank_by: int | None = None  # a resume variant; none — the profile (spec 011 §6.3)
    rank_document: int | None = None  # a TeX document, instead of a variant (spec 020 §5.1)

    def to_filters(self) -> FeedFilters:
        """Without what the route resolves: `expired_on` (it needs the settings) and «my
        skills» the match range is scored by (spec 011 §6.8)."""
        data = self.model_dump(include=set(FeedQuery.model_fields) - _ROUTE_RESOLVED)
        if data.pop("show_hidden") and self.visibility == "visible":
            data["visibility"] = "all"
        data["missing"] = [m for m in self.missing if m != "match"]
        data["match_none"] = "match" in self.missing
        extra = dict(item.split(":", 1) for item in self.extra if ":" in item)
        return FeedFilters(**data, extra=extra)


class FeedPageQuery(FeedQuery):
    sort: Literal["published", "first_seen", "relevance", "priority", "match"] = "match"
    order: Literal["desc", "asc"] = "desc"  # the sort direction (spec §8.1)
    cursor: str | None = None
    limit: int = Field(30, ge=1, le=100)


class CompanyApplication(BaseModel):
    """An application to a vacancy of the company (spec 021 §4.3)."""

    vacancy_id: int
    title: str
    applied_at: datetime
    stage: str
    outcome: str | None


class ReturnedChange(BaseModel):
    """A watched field the employer changed (spec 029 §4.3)."""

    vacancy_id: int
    revision_id: int
    field: str
    old: Any = None
    new: Any = None
    manual: Any = None  # the manual value of the field, if set


class VacancyItem(BaseModel):
    id: int
    source_id: str
    source_name: str
    platform: str
    title: str
    url: str | None
    published_at: datetime | None
    first_seen_at: datetime
    snippet: str
    metadata: dict[str, Any]  # the position's (spec 006 §3.4)
    group_id: int
    group_size: int = 1
    group_conflicts: int = 0  # unresolved metadata conflicts of the position (spec 006 §3.4)
    is_canonical: bool = True
    is_new: bool = False
    hidden: bool
    # Spec 029: why the position is hidden; the mark «returned» and what changed.
    hide_reasons: list[str] = []
    returned_at: datetime | None = None
    hidden_auto: bool = False  # hidden by the collector for the language (spec 030 §7)
    returned_changes: list[ReturnedChange] = []
    is_archived: bool
    has_overrides: bool
    rank: float | None = None
    match: Match | None = None  # how its skills match mine (spec 011 §6)
    # Spec 002: the user's own data.
    priority: int | None = None
    notes: str = ""
    stage: str | None = None  # None: no application
    outcome: str | None = None
    other_application: bool = False  # another vacancy of the group has an application
    # Spec 004 §3.3: an unconfirmed auto link of this vacancy / anyone in its group.
    link_pending: bool = False
    link_score: float | None = None
    group_pending: bool = False
    compare_with: int | None = None  # the pair for «ещё в N» → the comparison (spec 001 §8.1)
    followed_platform: str | None = None  # spec 005: data taken from this platform's page
    # Spec 021: the company of the registry (the position's; the vacancy's own in the card).
    company: str | None = None  # canonical name, or the spelling if not in the registry yet
    company_id: int | None = None
    company_raw: str | None = None  # the spelling of the metadata
    company_notes: str = ""
    company_applications: int = 0  # applications to other positions of the company
    company_last_application: CompanyApplication | None = None


class FeedPage(BaseModel):
    items: list[VacancyItem]
    next_cursor: str | None
    total: int | None = None  # only on the first page


class GroupMember(BaseModel):
    id: int
    source_id: str
    source_name: str
    title: str
    url: str | None
    published_at: datetime | None
    company: str | None = None
    location: list[str] = []
    place: list[str] = []  # spec 022 §4.2
    hidden: bool = False
    is_canonical: bool
    link_pending: bool = False
    link_score: float | None = None


class DedupStatus(BaseModel):
    """Spec 004: groups to confirm, recomputation progress."""

    pending_groups: int
    stale: int
    total: int


class DedupPreview(BaseModel):
    vacancies: int


class SimilarItem(BaseModel):
    vacancy: VacancyItem
    similarity: float


class MetadataPatch(BaseModel):
    """`set` values override platform data (`null` = explicitly empty); `reset` drops overrides."""

    set: dict[str, Any] = {}
    reset: list[str] = []


class VacancyCreate(BaseModel):
    """A vacancy created by hand (spec §5.5); what is entered is its "original"."""

    title: str = Field(min_length=1)
    url: str | None = None
    description_text: str | None = None
    published_at: datetime | None = None  # default: now
    metadata: dict[str, Any] = {}


class LinkSource(BaseModel):
    id: str
    name: str


class LinkCheck(BaseModel):
    """A pasted link (spec 023 §2, §7): what it points to, before loading."""

    platform: str | None  # null: not recognized
    url: str | None = None  # canonical
    chat: str | None = None  # a Telegram post: `@username` or `c/<id>`
    # Sources whose settings it may be loaded with, the default first (§4.1); empty: no choice.
    sources: list[LinkSource] = []
    existing: int | None = None  # the vacancy of this page, if stored (§3)
    error: str | None = None  # a redirect link failed to expand


class ByLinkRequest(BaseModel):
    url: str = Field(min_length=1)
    settings_source: str | None = None


class VacancyPatch(BaseModel):
    """Only the fields sent are changed; `priority: null` clears it. `hide_reasons` — of the
    position (spec 029 §3.2): a hidden one takes a new snapshot."""

    hidden: bool | None = None
    hide_reasons: list[HideReason] | None = None
    priority: int | None = Field(None, ge=1, le=5)
    notes: str | None = None


class LinkRequest(BaseModel):
    other_id: int


class BulkDeleteRequest(BaseModel):
    exclude: bool = True  # False: "не исключать" (spec §5.4)
    filters: FeedQuery = FeedQuery()
    dry_run: bool = True
    whole_groups: bool = False  # deduplicated feed: whole groups of the matching vacancies (§5.4)


class BulkHideRequest(BaseModel):
    """Hide the positions of the vacancies matching the filters (spec §8.3)."""

    filters: FeedQuery = FeedQuery()
    dry_run: bool = True
    hide_reasons: list[HideReason] | None = None  # set on every position hidden (spec 029 §3.2)


class CountResult(BaseModel):
    count: int
    applications: int = 0  # bulk deletion: how many of them have an application (spec 002 §3)
