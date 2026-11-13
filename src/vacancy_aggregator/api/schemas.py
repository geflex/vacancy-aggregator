"""API request/response models."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from vacancy_aggregator.cv.match import Match
from vacancy_aggregator.domain.feed import (
    ConfirmedField,
    ExcludeField,
    FeedFilters,
    MissingField,
    StrictField,
)

_ROUTE_RESOLVED = {"extra", "expired_on", "match_min", "match_max", "rank_by", "rank_document"}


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
    linked: bool | Literal["pending"] | None = None
    missing: list[MissingField | Literal["match"]] = []  # "match": no score (spec 011 §6.7)
    strict: list[StrictField] = []
    exclude: list[ExcludeField] = []
    confirmed: list[ConfirmedField] = []
    show_hidden: bool = False
    show_archived: bool = True
    extra: list[str] = []
    expired_on: date | None = None  # positions expired that day (spec 014 §5.2)
    match_min: int | None = Field(None, ge=0, le=100)  # the skill match range (spec 011 §6.7)
    match_max: int | None = Field(None, ge=0, le=100)
    rank_by: int | None = None  # a resume variant; none — the profile (spec 011 §6.3)
    rank_document: int | None = None  # a TeX document, instead of a variant (spec 020 §5.1)

    @property
    def filters_by_match(self) -> bool:
        return "match" in self.missing or self.match_min is not None or self.match_max is not None

    def to_filters(self) -> FeedFilters:
        """Without what the route resolves: `expired_on` (it needs the settings) and the skill
        match (it is computed in Python, spec 011 §6.4)."""
        data = self.model_dump(include=set(FeedQuery.model_fields) - _ROUTE_RESOLVED)
        data["missing"] = [m for m in self.missing if m != "match"]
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


class SkillIn(BaseModel):
    """A skills registry item (spec 007 §2)."""

    name: str
    synonyms: list[str] = []
    not_skill: bool = False


class SkillOut(SkillIn):
    vacancies: int  # with the skill in the effective metadata


class SkillsOut(BaseModel):
    skills: list[SkillOut]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registry
    total: int


class SkillWrite(BaseModel):
    skill: SkillIn
    version: str | None = None


class UnknownSkill(BaseModel):
    name: str
    vacancies: int


class SpecializationIn(BaseModel):
    """A specializations registry item (spec 013 §2)."""

    name: str
    synonyms: list[str] = []
    fallback: list[str] = []


class SpecializationOut(SpecializationIn):
    vacancies: int  # with the specialization in the effective metadata


class SpecializationsOut(BaseModel):
    specializations: list[SpecializationOut]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registries
    total: int


class SpecializationWrite(BaseModel):
    specialization: SpecializationIn
    version: str | None = None


class UnmatchedTitle(BaseModel):
    """Vacancy titles without a specialization (spec 013 §4.2), the most frequent spelling."""

    title: str
    vacancies: int


class PlaceIn(BaseModel):
    """A node of the places registry (spec 022 §2.1): a country (with `code`), a city or a
    region."""

    kind: Literal["country", "city", "region"]
    name: str
    synonyms: list[str] = []
    code: str | None = None  # a country's ISO 3166-1 alpha-2
    country: str | None = None  # a city's country


class PlaceCityOut(BaseModel):
    name: str
    synonyms: list[str]
    vacancies: int


class PlaceCountryOut(BaseModel):
    name: str
    code: str | None
    synonyms: list[str]
    vacancies: int  # with the country or any of its cities
    cities: list[PlaceCityOut]


class PlaceRegionOut(BaseModel):
    name: str
    synonyms: list[str]
    vacancies: int


class PlacesOut(BaseModel):
    countries: list[PlaceCountryOut]
    regions: list[PlaceRegionOut]
    ignore: list[str]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registries
    total: int


class PlaceWrite(BaseModel):
    place: PlaceIn
    version: str | None = None


class PlaceSynonymIn(BaseModel):
    synonym: str
    version: str | None = None


class PlaceIgnoreIn(BaseModel):
    ignore: list[str]
    version: str | None = None


class PlaceIgnoreAdd(BaseModel):
    text: str
    version: str | None = None


class UnmatchedLocation(BaseModel):
    """Location strings without a single place (spec 022 §4.3), the most frequent spelling."""

    text: str
    vacancies: int


class DedupPreview(BaseModel):
    vacancies: int


class CompanyNameOut(BaseModel):
    id: int
    name: str
    origin: str  # auto | manual (spec 021 §2)
    vacancies: int = 0


class CompanyOut(BaseModel):
    id: int
    name: str
    notes: str
    names: list[CompanyNameOut]
    vacancies: int
    applications: int


class CompanyDetail(CompanyOut):
    applications_list: list[CompanyApplication]


class CompanyPatch(BaseModel):
    name: str | None = None
    notes: str | None = None


class CompanyMerge(BaseModel):
    from_id: int


class CompanyDistinct(BaseModel):
    a_id: int
    b_id: int


class CompanyDuplicate(BaseModel):
    a: CompanyOut
    b: CompanyOut
    reason: Literal["translit", "prefix", "similar"]


class VacancyDetail(VacancyItem):
    description_html: str | None
    description_text: str
    source_metadata: dict[str, Any]
    manual_metadata: dict[str, Any]
    position_metadata: dict[str, Any]  # `metadata` here is the vacancy's own (spec 006 §3.4)
    # The vacancy's company block (spec 021 §4.3): other spellings and every application to it.
    company_names: list[str] = []
    company_applications_list: list[CompanyApplication] = []
    metadata_origin: dict[str, str]
    platform_title: str
    added_by_link: bool = False  # spec 023: refreshed from the page it was added by
    # The platform's description when it is overridden by hand (spec §8.3: "show the original").
    platform_description_html: str | None = None
    platform_description_text: str | None = None
    group: list[GroupMember] = []
    application: "ApplicationOut | None" = None
    cv_variants: "list[CvVariantRef]" = []  # resumes made for this vacancy (spec 009 §4.3)
    # Spec 005: the platform vacancy the data comes from, and the post's own text.
    followed_url: str | None = None
    post_text: str | None = None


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


class ByLinkResult(BaseModel):
    """A queued run, or the vacancy of the page if it is already stored (spec 023 §7)."""

    run: "RunOut | None" = None
    existing: int | None = None


class VacancyPatch(BaseModel):
    """Only the fields sent are changed; `priority: null` clears it."""

    hidden: bool | None = None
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


class CountResult(BaseModel):
    count: int
    applications: int = 0  # bulk deletion: how many of them have an application (spec 002 §3)


class RunRequest(BaseModel):
    source_ids: list[str] | None = None  # all enabled sources when empty


class SourceOrder(BaseModel):
    ids: list[str]


class EnqueueResult(BaseModel):
    batch_id: uuid.UUID
    queued: list[str]
    busy: list[str]


class RunOut(BaseModel):
    id: int
    source_id: str
    batch_id: uuid.UUID
    trigger: str
    status: str
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    fetched: int
    matched: int
    created: int
    updated: int
    skipped: int
    error: str | None
    vacancy_id: int | None = None  # a one-vacancy refresh (spec §8.3)

    model_config = {"from_attributes": True}


class SearchUrl(BaseModel):
    label: str
    url: str


class SourceOut(BaseModel):
    id: str
    name: str
    platform: str
    enabled: bool
    in_config: bool
    schedule: str | None
    url: str | None = None
    search_urls: list[SearchUrl] = []  # web platforms: first page of every preset
    total: int
    new_count: int
    last_run: RunOut | None
    running: bool


class ExclusionOut(BaseModel):
    id: int
    source_id: str
    external_id: str
    title: str
    company: str | None
    url: str | None
    deleted_at: datetime

    model_config = {"from_attributes": True}


class ExclusionPage(BaseModel):
    items: list[ExclusionOut]
    total: int


class IdsRequest(BaseModel):
    ids: list[int]


class SettingsOut(BaseModel):
    document: dict[str, Any]  # what the YAML file contains
    effective: dict[str, Any]  # with defaults applied
    raw: str
    path: str
    version: str  # hash of the file text: sent back on save to detect concurrent edits
    warnings: list[str] = []  # unknown keys, ignored (spec §9)


class SettingsDocument(BaseModel):
    document: dict[str, Any]
    version: str | None = None
    recalculate_deadline: bool = (
        False  # past days as if the deadline had always been this (014 §2.1)
    )


class SettingsRaw(BaseModel):
    text: str
    version: str | None = None


class FieldOut(BaseModel):
    name: str
    type: str
    label: str
    values: list[str]


class ExtractIn(BaseModel):
    text: str = Field(max_length=200_000)


class MentionOut(BaseModel):
    field: str
    value: str
    start: int
    end: int


class ExtractOut(BaseModel):
    """The extractor on arbitrary text, for the property picker (spec 008 §7)."""

    metadata: dict[str, Any]
    mentions: list[MentionOut]


class Facets(BaseModel):
    values: dict[str, list[tuple[str, int]]]
    # The company filter (spec 021 §4.1): [id, canonical name, vacancies].
    companies: list[tuple[int, str, int]] = []
    extra_keys: list[str]


class ResumeOut(BaseModel):
    name: str
    content_type: str
    size: int
    source_name: str | None = None  # a variant snapshot's source (spec 010 §4)


class ApplicationEventOut(BaseModel):
    id: int
    created_at: datetime
    kind: str
    from_value: str | None
    to_value: str | None
    comment: str


class ApplicationOut(BaseModel):
    vacancy_id: int
    applied_at: datetime
    stage: str
    outcome: str | None
    cover_letter: str
    resume: ResumeOut
    cv_variant: "CvVariantRef | None" = None  # the resume file is a snapshot of it (spec 009 §7)
    cv_snapshot: "CvVariantRef | None" = None  # the library item (spec 016 §9)
    cv_file: "CvVariantRef | None" = None
    cv_document: "CvVariantRef | None" = None  # the TeX document of its snapshot (spec 020 §6)
    events: list[ApplicationEventOut]
    can_cancel: bool


class StageChange(BaseModel):
    stage: str
    comment: str


class OutcomeChange(BaseModel):
    outcome: str | None
    comment: str


class CatalogItem(BaseModel):
    value: str | int
    label: str


class ApplicationCatalog(BaseModel):
    priorities: list[CatalogItem]
    stages: list[CatalogItem]
    outcomes: list[CatalogItem]


class BoardItem(BaseModel):
    vacancy: VacancyItem
    applied_at: datetime
    last_event_at: datetime


# --- spec 006: positions, comparison ------------------------------------------------------


class CompareVacancy(BaseModel):
    id: int
    group_id: int
    source_id: str
    source_name: str
    platform: str
    url: str | None
    published_at: datetime | None
    is_archived: bool
    is_canonical: bool
    link_pending: bool = False
    link_score: float | None = None
    title: str
    platform_title: str
    description_text: str  # effective
    platform_description_text: str | None  # set when the description is overridden by hand
    manual_metadata: dict[str, Any]
    metadata_origin: dict[str, str]


class CompareValue(BaseModel):
    value: Any = None
    tier: int  # 3 manual, 2 platform, 1 extracted (spec 006 §3.2)


class CompareField(BaseModel):
    key: str  # a metadata field; "salary": the five salary fields at once
    label: str
    type: str  # FieldType, or "salary" / "extra"
    status: str  # same | filled | union | by_trust | conflict | resolved | empty
    value: Any = None  # the position's
    resolution: dict[str, Any] | None = None
    values: dict[int, CompareValue]  # by vacancy id


class ComparePreview(BaseModel):
    filled: int = 0
    union: int = 0
    conflicts: int = 0


class CompareOut(BaseModel):
    """Vacancies of the positions of both sides and the merge (spec 006 §4); for different
    positions — a preview of the merge linking would make (the first one's position wins)."""

    same_position: bool
    group_id: int | None  # the position, when both sides are in it
    vacancies: list[CompareVacancy]  # the requested ones first
    fields: list[CompareField]
    preview: ComparePreview
    similarity: float | None = None  # of the first two


class ResolutionIn(BaseModel):
    """`from`: take the value of this vacancy; else `value` (null: explicitly empty)."""

    from_: int | None = Field(None, alias="from")
    value: Any = None

    model_config = {"populate_by_name": True}


class ResolveAllIn(BaseModel):
    from_: int = Field(alias="from")

    model_config = {"populate_by_name": True}


class PendingNext(BaseModel):
    group_id: int
    ids: list[int]  # [linked vacancy, unconfirmed one]


# --- resumes (spec 009) --------------------------------------------------------------------------


class CvVariantRef(BaseModel):
    id: int
    name: str


class CvProfileOut(BaseModel):
    document: dict[str, Any]
    version: int
    updated_at: datetime


class CvProfileIn(BaseModel):
    document: dict[str, Any]
    version: int | None = None


class CvProfileVersionRestore(BaseModel):
    version: int | None = None


class CvVacancyRef(BaseModel):
    id: int
    title: str
    company: str | None


class CvVariantOut(BaseModel):
    id: int
    name: str
    parent_id: int | None
    vacancy: CvVacancyRef | None
    lang: str
    level: str
    updated_at: datetime
    errors: int
    warnings: int


class CvVariantMatch(BaseModel):
    variant_id: int
    match: Match | None


class CvSnapshotMatch(BaseModel):
    snapshot_id: int
    match: Match | None


class CvDocumentMatch(BaseModel):
    document_id: int
    match: Match | None


class CvMatchesOut(BaseModel):
    """The profile, every variant and snapshot against one vacancy (spec 011 §6.6, 016 §8)."""

    profile: Match | None
    variants: list[CvVariantMatch]
    snapshots: list[CvSnapshotMatch] = []
    documents: list["CvDocumentMatch"] = []  # spec 020 §5.1


class CvCopyIn(BaseModel):
    """Spec 016 §7; `parent_id` left out — the same parent as the copied variant."""

    name: str | None = None
    parent_id: int | None = None
    vacancy_id: int | None = None


class CvLibraryApplication(BaseModel):
    vacancy_id: int
    title: str
    company: str | None
    stage: str
    outcome: str | None
    applied_at: datetime


class CvVersionRef(BaseModel):
    id: int
    number: int
    created_at: datetime


class CvSnapshotOut(BaseModel):
    """Spec 016 §3."""

    id: int
    name: str
    variant: CvVariantRef | None
    lang: str | None
    level: str | None
    pdf_name: str
    pdf_size: int
    source_name: str | None
    has_markdown: bool
    has_text: bool
    errors: int
    warnings: int
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication]
    document: CvVariantRef | None = None  # a TeX document's snapshot (spec 020 §6)
    has_base: bool = False  # spec 017 §4: can be copied / inherited from
    profile_version: CvVersionRef | None = None
    children: list[CvVariantRef] = []


class CvSnapshotCopy(BaseModel):
    """Spec 017 §5.2: `base` — «как в снимке» (`snapshot`) or the current profile."""

    name: str | None = None
    vacancy_id: int | None = None
    base: Literal["snapshot", "current"] = "snapshot"


class CvFileOut(BaseModel):
    """Spec 016 §4."""

    id: int
    name: str
    filename: str
    content_type: str
    size: int
    lang: str | None
    level: str | None
    note: str
    origin: str
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication]


class CvDocumentOut(BaseModel):
    """A TeX document (spec 020 §4); `body` — only for one document, not in lists."""

    id: int
    name: str
    lang: str | None
    level: str | None
    note: str | None
    vacancy: "CvVacancyRef | None"
    source_variant: CvVariantRef | None
    source_snapshot: CvVariantRef | None
    skills: dict[str, float | None]  # skill → years; None — without years (§5.1, 018 §3.6)
    build_ok: bool | None
    build_pages: int | None
    build_error: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    applications: list[CvLibraryApplication] = []
    snapshots: list[CvVariantRef] = []
    body: str | None = None


class CvDocumentCreate(BaseModel):
    origin: Literal["empty", "variant", "snapshot", "document"]
    source_id: int | None = None
    name: str | None = None
    vacancy_id: int | None = None


class CvDocumentSave(BaseModel):
    body: str
    version: int


class CvDocumentPatch(BaseModel):
    name: str | None = None
    lang: str | None = None
    level: str | None = None
    note: str | None = None
    vacancy_id: int | None = None
    skills: dict[str, float | None] | None = None


class CvDocumentPreview(BaseModel):
    body: str


class CvRename(BaseModel):
    name: str


class CvFilePatch(BaseModel):
    name: str | None = None
    lang: str | None = None
    level: str | None = None
    note: str | None = None


class CvVariantDetail(CvVariantOut):
    own: dict[str, Any]  # the variant's overrides
    inherited: dict[str, Any]  # the merged overrides of its ancestors (and a snapshot's base)
    resolution: dict[str, Any]  # cv, issues, elements (`cv.resolve.Resolution`)
    parent_snapshot: "CvVariantRef | None" = None  # spec 017 §5.4 (at the chain's root)
    root_id: int = 0  # the chain's root: pinning and «Перенести» are its (spec 017 §5.3)
    profile_version: CvVersionRef | None = None  # pinned
    profile: dict[str, Any] | None = None  # the pinned version's document, for the editor


class CvVariantCreate(BaseModel):
    name: str
    parent_id: int | None = None
    vacancy_id: int | None = None
    overrides: dict[str, Any] = {}


class CvVariantPatch(BaseModel):
    """Only the fields present are changed; `overrides` is the variant's own, as a whole."""

    name: str | None = None
    parent_id: int | None = None
    vacancy_id: int | None = None
    overrides: dict[str, Any] | None = None
    detach: bool = False


class CvTemplateCreate(BaseModel):
    name: str
    copy_from: str  # a template id: built-in or own (spec 010 §3.1)


class CvTemplatePatch(BaseModel):
    name: str | None = None
    body: str | None = None


class CvTemplateCheck(BaseModel):
    body: str  # unsaved text of the template
    variant_id: int  # the variant to build with it


# Forward references to models defined below the ones using them.
ApplicationOut.model_rebuild()
VacancyDetail.model_rebuild()


class TodayStats(BaseModel):
    """The header's progress and the deadline policy for the feed and the card (spec 014 §6)."""

    day: date
    applications: int
    goal: int | None  # None: no goal
    expiring: int  # positions whose last day is today, without an application yet
    deadline_days: int
    deadline_warn_days: int
    timezone: str


class DayStatsOut(BaseModel):
    day: date
    new: int
    applications: int
    goal: int | None
    hidden: int
    expired: int


# --- LLM cover letters (spec 015) ----------------------------------------------------------------


class LlmKeyStatus(BaseModel):
    set: bool
    last4: str | None = None
    source: Literal["settings", "env"] | None = None


class LlmProviderIO(BaseModel):
    id: str
    name: str = ""
    protocol: Literal["anthropic", "openai"]
    base_url: str | None = None
    api_key_env: str | None = None
    pdf_input: bool = False


class LlmPresetIO(BaseModel):
    id: str
    name: str = ""
    provider: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    system_prompt: str = ""
    pdf_input: bool | None = None


class AnalystPresetIO(BaseModel):
    """A preset of the analyst (spec 025 §6): a prompt per step, empty — the built-in one."""

    id: str
    name: str = ""
    provider: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)


# A preset of the interview preparation (spec 026 §9): the same shape, its own steps.
InterviewPresetIO = AnalystPresetIO


class LlmConfigOut(BaseModel):
    providers: list[LlmProviderIO]
    presets: list[LlmPresetIO]
    default_preset: str | None
    errors: list[str]
    version: str
    keys: dict[str, LlmKeyStatus]
    known_params: dict[str, list[str]]
    default_system_prompt: str
    analyst_presets: list[AnalystPresetIO] = Field(default_factory=list)
    default_analyst_preset: str | None = None
    default_analyst_prompts: dict[str, str] = Field(default_factory=dict)  # step → built-in
    interview_presets: list[InterviewPresetIO] = Field(default_factory=list)
    default_interview_preset: str | None = None
    default_interview_prompts: dict[str, str] = Field(default_factory=dict)


class LlmConfigWrite(BaseModel):
    providers: list[LlmProviderIO]
    presets: list[LlmPresetIO]
    default_preset: str | None = None
    version: str | None = None
    # Not sent — kept as they are (forms that edit only the cover-letter presets).
    analyst_presets: list[AnalystPresetIO] | None = None
    default_analyst_preset: str | None = None
    interview_presets: list[InterviewPresetIO] | None = None
    default_interview_preset: str | None = None


# --- analyst (spec 025 §7.3) ---------------------------------------------------------------------


class AnalystPresetRef(BaseModel):
    id: str
    title: str


class AnalystStatus(BaseModel):
    available: bool
    reason: str | None  # what to set up when it is not
    presets: list[AnalystPresetRef]
    default_preset: str | None


class AnalystAsk(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    preset_id: str | None = None


class AnalystRunSummary(BaseModel):
    id: int
    created_at: datetime
    question: str
    preset_id: str | None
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


# --- interview preparation (spec 026 §8.4) -------------------------------------------------------


class InterviewStatus(BaseModel):
    available: bool
    reason: str | None  # what to set up when it is not
    presets: list[AnalystPresetRef]
    default_preset: str | None
    questions: int
    mode: Literal["train", "exam"]
    profile_context: Literal["none", "years", "full"]
    due_topics: int  # topics whose review is due


class InterviewPlannedTopic(BaseModel):
    topic: str
    weight: float
    difficulty: int
    due: bool
    weak: bool
    in_vacancy: bool


class InterviewVacancyPlan(BaseModel):
    vacancy_id: int
    title: str
    seniority: str | None
    topics: list[InterviewPlannedTopic]


class InterviewCreate(BaseModel):
    vacancy_id: int | None = None  # None — a review session
    topics: list[str] | None = Field(None, max_length=100)  # None — the plan as proposed
    questions: int | None = Field(None, ge=1, le=100)
    mode: Literal["train", "exam"] | None = None
    profile_context: Literal["none", "years", "full"] | None = None
    preset_id: str | None = None


class InterviewReply(BaseModel):
    answer: str | None = Field(None, max_length=20000)
    dont_know: bool = False


class InterviewAnswerOut(BaseModel):
    id: int
    n: int
    topic: str
    subtopic: str
    difficulty: int
    question: str
    answer: str | None
    score: int | None
    correct: str
    missing: list[str]
    reference: str
    asked_at: datetime
    answered_at: datetime | None
    wrong_grade: bool
    wrong_comment: str


class InterviewSessionSummary(BaseModel):
    id: int
    created_at: datetime
    finished_at: datetime | None
    kind: Literal["vacancy", "review"]
    vacancy_id: int | None
    vacancy_title: str
    mode: Literal["train", "exam"]
    questions: int
    answered: int
    avg_score: float | None
    status: str
    model: str
    topics: list[Any]  # the chosen topics' names in the plan's order; full items in the session


class InterviewSessionOut(InterviewSessionSummary):
    profile_context: str
    preset_id: str | None
    topics: list[Any]
    context: dict[str, Any]
    prompts: dict[str, Any]
    tokens: dict[str, Any]
    summary: dict[str, Any] | None
    state: Literal["new", "waiting", "pending", "finished"]
    answers: list[InterviewAnswerOut]


class InterviewAnswerSession(BaseModel):
    id: int
    created_at: datetime
    kind: Literal["vacancy", "review"]
    vacancy_id: int | None
    vacancy_title: str
    mode: Literal["train", "exam"]
    status: str


class InterviewTopicAnswerOut(InterviewAnswerOut):
    """A question on a topic with its session (spec 026 §8.5)."""

    session: InterviewAnswerSession


class InterviewTopicOut(BaseModel):
    topic: str
    answers: int
    dont_know: int
    avg_score: float
    weakness: float
    weak: bool
    unlearned: bool
    last_difficulty: int
    box: int
    due_at: datetime
    due: bool


class InterviewAnswerPatch(BaseModel):
    wrong_grade: bool
    comment: str = ""


class LlmKeyWrite(BaseModel):
    value: str


class GenerationOut(BaseModel):
    id: int
    created_at: datetime
    vacancy_id: int | None
    vacancy_title: str | None
    cv_variant_id: int | None
    resume_mode: str
    resume_filename: str | None
    preset_id: str | None
    provider_id: str
    protocol: str
    model: str
    params: dict[str, Any]
    lang: str
    output: str
    status: str
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int | None
    rating: int | None
    note: str
    applied: bool


class GenerationDetail(GenerationOut):
    system_prompt: str
    user_prompt: str
    resume_sha256: str | None


class GenerationsPage(BaseModel):
    items: list[GenerationOut]
    total: int


class GenerationPatch(BaseModel):
    rating: int | None = Field(None, ge=1, le=5)
    note: str | None = None


class GenerationIds(BaseModel):
    ids: list[int]


class GenerationSummaryRow(BaseModel):
    preset_id: str | None
    provider_id: str
    model: str
    count: int
    rated: int
    avg_rating: float | None
    avg_input_tokens: float | None
    avg_output_tokens: float | None
    avg_duration_ms: float | None
    applied: int
    errors: int


class SavedFilterOut(BaseModel):
    """A saved filter set (spec §8.2, B58): `query` is the feed's URL query without the source."""

    model_config = {"from_attributes": True}

    id: int
    name: str
    query: str
    updated_at: datetime


class SavedFilterIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    query: str = Field(min_length=1, max_length=10_000)


class SavedFilterPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    query: str | None = Field(None, min_length=1, max_length=10_000)


ByLinkResult.model_rebuild()
