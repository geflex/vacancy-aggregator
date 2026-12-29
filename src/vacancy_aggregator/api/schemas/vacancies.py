"""The feed, vacancies, links and bulk actions (spec 001 §5.3, §8; 004; 023)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.config.models import HideReason
from vacancy_aggregator.cv.match import Match
from vacancy_aggregator.domain.feed import (
    FeedQuery,
)


class FeedPageQuery(FeedQuery):
    sort: Literal["published", "first_seen", "last_published", "relevance", "priority", "match"] = (
        "match"
    )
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


class PublicationRef(BaseModel):
    """A publication date of the position and the source that gave it (spec 048 §4.1)."""

    at: datetime
    source_id: str
    source_name: str


class VacancyItem(BaseModel):
    creation_method: Literal["manual", "by_link", "collected"]
    id: int
    source_id: str
    source_name: str
    platform: str
    title: str
    url: str | None
    published_at: datetime | None
    first_seen_at: datetime
    # Spec 048 §4.1: the position's first and last publication, each with the source that gave
    # it; `published_at` stays the vacancy's own date (comparison, history, notifications).
    first_publication: PublicationRef
    last_publication: PublicationRef
    snippet: str
    metadata: dict[str, Any]  # the position's (spec 006 §3.4)
    # Spec 052 §3.10: platform / extracted / llm / manual / mixed / missing per field.
    metadata_origins: dict[str, str] = Field(default_factory=dict)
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


class SkillSimilarItem(BaseModel):
    """A candidate of the skills block (spec 042 §4.2): no more than 10 common names."""

    vacancy: VacancyItem
    similarity: float
    common: list[str] = []


class DuplicatesCounts(BaseModel):
    linked: int
    pending: int
    text: int
    skills: int


class VacancyDuplicates(BaseModel):
    """The duplicates tab and its counters in one answer (spec 042 §6)."""

    counts: DuplicatesCounts
    text: list[SimilarItem] = []
    skills: list[SkillSimilarItem] = []
    # The stored text pairs do not cover the current settings (§4.1): «похожесть пересчитывается».
    text_stale: bool = False


class MetadataPatch(BaseModel):
    """`set` values override platform data (`null` = explicitly empty); `reset` drops overrides."""

    set: dict[str, Any] = {}
    reset: list[str] = []


class VacancyCreate(BaseModel):
    """A vacancy created by hand (spec §5.5); what is entered is its "original"."""

    source_id: str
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
