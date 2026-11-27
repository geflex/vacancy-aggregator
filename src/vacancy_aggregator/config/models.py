"""Pydantic models of `config/settings.yaml` (spec §9)."""

import re
from collections.abc import Sequence
from datetime import timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from vacancy_aggregator.config.templates import DEFAULT_TEMPLATE, validate_template
from vacancy_aggregator.language_names import LANGUAGE_CODES
from vacancy_aggregator.telegram_links import parse_telegram_link

_DURATION_RE = re.compile(r"^(\d+)\s*([smhdw])$")
_DURATION_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_SOURCE_ID_RE = r"^[a-z0-9][a-z0-9_-]*$"
MANUAL_SOURCE_ID = "manual"  # reserved: vacancies created by hand (spec §5.5)


def parse_duration(value: str) -> timedelta:
    """Parse `30m`, `2h`, `7d`, ... into a timedelta."""
    match = _DURATION_RE.match(value.strip())
    if not match:
        raise ValueError(f"invalid duration {value!r}, expected e.g. '30m', '2h', '7d'")
    amount, unit = match.groups()
    if int(amount) == 0:
        raise ValueError("duration must be positive")
    return timedelta(**{_DURATION_UNITS[unit]: int(amount)})


def _validate_duration(value: str) -> str:
    parse_duration(value)
    return value


def schedule_interval(schedule: str) -> timedelta | None:
    """The interval of an interval schedule (`2h`); None for cron."""
    return parse_duration(schedule) if _DURATION_RE.match(schedule.strip()) else None


def _validate_schedule(value: str) -> str:
    """A schedule is either an interval (`2h`) or a 5-field cron expression."""
    if _DURATION_RE.match(value.strip()):
        return _validate_duration(value)
    try:
        CronTrigger.from_crontab(value)
    except ValueError as exc:
        raise ValueError(f"invalid schedule {value!r}: neither interval nor cron ({exc})") from exc
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


Duration = Annotated[str, AfterValidator(_validate_duration)]
"""`30m`, `2h`, `7d`, ..."""
Schedule = Annotated[str, AfterValidator(_validate_schedule)]
"""Interval (`2h`) or cron (`0 9 * * 1-5`)."""


def _validate_delay(value: tuple[float, float]) -> tuple[float, float]:
    low, high = value
    if not 0 <= low <= high <= 300:
        raise ValueError("request_delay must be [min, max] seconds with 0 <= min <= max <= 300")
    return value


RequestDelay = Annotated[tuple[float, float], AfterValidator(_validate_delay)]
"""Pause between page loads, seconds: random in [min, max] (spec §6.0)."""


class DedupSettings(_Model):
    similarity_threshold: float = Field(0.6, ge=0, le=1)
    max_candidates: int = Field(20, ge=1, le=200)
    # Spec 042 §4.2: similarity by skills inside the company of the registry, and the filters.
    skills_threshold: float = Field(0.6, ge=0, le=1)
    skills_exclude_other_grade: bool = False
    skills_exclude_other_role: bool = False
    # Spec 004 §3.1: `None` turns auto-linking off.
    auto_link_threshold: float | None = Field(0.7, ge=0, le=1)
    auto_link_same_company_only: bool = False

    @model_validator(mode="after")
    def _auto_link_above_suggestions(self) -> "DedupSettings":
        if self.auto_link_threshold is not None and (
            self.auto_link_threshold < self.similarity_threshold
        ):
            raise ValueError("auto_link_threshold must be ≥ similarity_threshold")
        return self


class NotificationSet(_Model):
    """A saved feed filter set in the notification summary, in message order (spec 038 §3.1)."""

    id: int = Field(ge=1)
    # Vacancies of this set listed in one message; its count does not depend on it.
    # 0: the set is not shown at all (spec 039 §3.1).
    max_items: int = Field(10, ge=0, le=50)


class NotificationRun(_Model):
    """The message right after a run or a batch of runs (spec 039 §3.1)."""

    enabled: bool = True
    # A permission for runs started by hand or from the CLI; scheduled batches always notify.
    manual: bool = True


class NotificationDigest(_Model):
    """The scheduled message over the runs since the last one (spec 039 §6)."""

    enabled: bool = False
    schedule: Schedule = "0 9 * * *"


class NotificationSettings(_Model):
    enabled: bool = False
    chat_id: int | str | None = None
    # One Jinja template for run messages and the digest (spec 039 §3.2); empty — send nothing.
    template: str = DEFAULT_TEMPLATE
    run: NotificationRun = NotificationRun()
    digest: NotificationDigest = NotificationDigest()
    # The built-in «Все» set goes last and is not reorderable; this is its items limit.
    all_max_items: int = Field(10, ge=0, le=50)
    sets: list[NotificationSet] = []
    # A vacancy of an earlier set is not listed in the next ones (its count stays).
    dedupe_sets: bool = True

    @field_validator("template")
    @classmethod
    def _template_syntax(cls, v: str) -> str:
        return validate_template(v)

    @field_validator("sets")
    @classmethod
    def _unique_sets(cls, v: list[NotificationSet]) -> list[NotificationSet]:
        seen: set[int] = set()
        for item in v:
            if item.id in seen:
                raise ValueError(f"notification set {item.id} is listed twice")
            seen.add(item.id)
        return v

    @model_validator(mode="after")
    def _chat_required(self) -> "NotificationSettings":
        if self.enabled and self.chat_id is None:
            raise ValueError("notifications.chat_id is required when notifications are enabled")
        return self


class WorkerSettings(_Model):
    concurrency: int = Field(2, ge=1, le=8)
    # How long a stopped worker waits for its active runs (spec 040 §6.1).
    shutdown_grace_s: int = Field(120, ge=0, le=3600)
    # A run without progress for this long cancels itself (spec 040 §5.3); 0 — off.
    stall_timeout_s: int = Field(1200, ge=0, le=86400)


class CollectionSettings(_Model):
    """Collecting in general (spec 036 §3–§5)."""

    # Automatic runs by schedule; manual runs and single-vacancy refreshes are not affected.
    scheduled: bool = True
    # Known vacancies are opened again at most this often (spec 036 §4).
    recheck_interval: Duration = "1d"
    # Ids of saved feed filter sets (spec 001 §8.2): the vacancies to recheck; empty — none.
    recheck_sets: list[int] = []
    # Consecutive misses before a vacancy is archived (spec 036 §5.3); a source may override.
    archive_misses: int = Field(3, ge=1)


class ApplicationSettings(_Model):
    """Apply deadline and the daily goal (spec 014 §2)."""

    # Apply within N days after publication; also the feed's default period (spec 014 §3).
    deadline_days: int = Field(7, ge=1, le=365)
    # Highlight in the feed when this many days or fewer are left.
    deadline_warn_days: int = Field(1, ge=0, le=365)
    # Applications a day; 0: no goal.
    daily_goal: int = Field(7, ge=0, le=1000)


# Reasons to hide a position (spec 029 §3.1); `company` and `other` watch nothing.
# `english` — the English level required, `language` — the language of the text (spec 030 §3).
HideReason = Literal[
    "salary",
    "experience",
    "english",
    "language",
    "location",
    "employment",
    "stack",
    "requirements",
    "company",
    "other",
]
WatchedReason = Literal[
    "salary",
    "experience",
    "english",
    "language",
    "location",
    "employment",
    "stack",
    "requirements",
]
ReturnMode = Literal["off", "any", "better"]


class HidingSettings(_Model):
    """Returning hidden positions when the employer changes a hiding reason (spec 029 §5)."""

    # `return` is a keyword: the field is `return_`, the YAML and JSON key `return`.
    model_config = ConfigDict(extra="forbid", validate_by_name=True, serialize_by_alias=True)

    return_: ReturnMode = Field("better", alias="return")
    reasons: dict[WatchedReason, ReturnMode] = {}

    def mode_for(self, reason: str) -> ReturnMode:
        return self.reasons.get(reason, self.return_)  # type: ignore[call-overload]


LanguageMode = Literal["off", "detect", "hide", "delete"]


class VacancyLanguageSettings(_Model):
    """The language of a vacancy's text and what to do with new ones in other languages
    (spec 030 §5)."""

    mode: LanguageMode = "hide"
    allowed: list[str] = ["ru", "en"]
    # The share of the text from which a language counts as the vacancy's (§4.2).
    min_share: float = Field(0.2, ge=0.05, le=0.5)

    @field_validator("allowed")
    @classmethod
    def _known_codes(cls, v: list[str]) -> list[str]:
        codes = list(dict.fromkeys(c.strip().lower() for c in v))
        unknown = [c for c in codes if c not in LANGUAGE_CODES]
        if unknown:
            raise ValueError(f"unknown language codes: {', '.join(unknown)}")
        return codes

    @model_validator(mode="after")
    def _allowed_required(self) -> "VacancyLanguageSettings":
        if self.mode in ("hide", "delete") and not self.allowed:
            raise ValueError("allowed must not be empty in modes hide and delete")
        return self


class RankingSettings(_Model):
    """How the skill match is scored (spec 011 §6.2)."""

    # Missing skills of a vacancy with few skills cost less: divided by at least 4 (§6.2).
    soften_few_skills: bool = True


class AnalystSettings(_Model):
    """Limits of the analyst (spec 025 §9)."""

    # Attempts to write the query (an empty result's retry counts too).
    max_attempts: int = Field(3, ge=1, le=10)
    # Lookups in the dictionaries per run (§4.2); they spend no attempts. 0 — no lookups.
    max_lookups: int = Field(3, ge=0, le=10)
    lookup_rows: int = Field(30, ge=1, le=200)
    statement_timeout: Duration = "5s"
    # Rows in the result and in the answer's prompt.
    row_limit: int = Field(200, ge=1, le=5000)
    answer_rows: int = Field(50, ge=1, le=1000)
    # Tokens a run may spend, input and output together.
    max_run_tokens: int = Field(60000, ge=1000)


class InterviewSettings(_Model):
    """The interview preparation (spec 026 §9)."""

    questions: int = Field(15, ge=1, le=100)  # in a session by default
    mode: Literal["train", "exam"] = "train"
    # The resume's experience in the question's prompt (§4.1).
    profile_context: Literal["none", "years", "full"] = "none"
    profile_chars: int = Field(3000, ge=200, le=20000)
    max_per_topic: int = Field(3, ge=1, le=20)
    review_per_topic: int = Field(2, ge=1, le=10)
    window: int = Field(10, ge=1, le=100)  # last answers of a topic for its mean score
    intervals: list[int] = Field(default_factory=lambda: [1, 3, 7, 14, 30], min_length=1)  # days
    vacancy_chars: int = Field(6000, ge=500, le=50000)
    max_session_tokens: int = Field(150000, ge=1000)
    abandon_after: Duration = "30d"

    @field_validator("intervals")
    @classmethod
    def _intervals(cls, value: list[int]) -> list[int]:
        if any(v < 1 for v in value) or value != sorted(value):
            raise ValueError("интервалы — дни по возрастанию, от 1")
        return value


def _validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown time zone {value!r}, expected e.g. 'Europe/Minsk'") from exc
    return value


TimeZone = Annotated[str, AfterValidator(_validate_timezone)]
"""An IANA time zone name: `Europe/Minsk`."""


class SourceBase(_Model):
    id: str = Field(pattern=_SOURCE_ID_RE)
    name: str | None = None
    enabled: bool = True
    schedule: Schedule | None = None
    schedule_jitter: Duration | None = None
    max_age: Duration | None = None
    # Consecutive misses before the vacancy is archived; none — `collection.archive_misses`.
    archive_misses: int | None = Field(None, ge=1)
    request_delay: RequestDelay | None = None
    max_items_per_run: int | None = Field(None, ge=1)
    block_resources: bool | None = None
    # `keywords` replaces the global list, `extra_keywords` extends it (spec §4);
    # an empty list turns the keyword filter off (003 §2).
    keywords: list[str] | None = None
    extra_keywords: list[str] = []
    exclude_keywords: list[str] | None = None
    extra_exclude_keywords: list[str] = []


class WebParams(BaseModel):
    """Platform search parameters, passed to the search as is."""

    model_config = ConfigDict(extra="allow")


def preset_key(params: dict[str, Any]) -> str:
    """Stable key of a search (sorted query string): cursors survive reordering presets."""
    return "&".join(f"{k}={params[k]}" for k in sorted(params))


class HhParams(WebParams):
    area: list[int] | None = None
    work_format: list[str] | None = None
    search_field: list[str] | None = None

    @field_validator("area", "work_format", "search_field", mode="before")
    @classmethod
    def _one_value(cls, value: Any) -> Any:
        """The key-value editor saves a single value as a scalar (spec 001 §8.5)."""
        return [value] if isinstance(value, str | int) else value


class WebSource(SourceBase):
    """Web platform: `params` common to every search, `param_presets` laid over them (003 §2)."""

    params: WebParams = WebParams()
    # Sequence: a platform narrows the item type (HhSource), a list would be invariant.
    param_presets: Sequence[WebParams] = []

    def search_params(self) -> list[dict[str, Any]]:
        """One dict per search: preset over params, `None` dropped; no presets -> params alone.

        Only keys written in the preset count: `key: null` there removes a common param.
        """
        common = self.params.model_dump()
        searches = []
        for preset in self.param_presets or [WebParams()]:
            merged = {**common, **preset.model_dump(exclude_unset=True)}
            searches.append({k: v for k, v in merged.items() if v is not None})
        return searches


class HhSource(WebSource):
    platform: Literal["hh"]
    params: HhParams = HhParams()
    param_presets: list[HhParams] = []


class TalantoSource(WebSource):
    platform: Literal["talanto"]


class HirifySource(WebSource):
    platform: Literal["hirify"]


class RvcSource(WebSource):
    platform: Literal["rvc"]


class HabrSource(WebSource):
    platform: Literal["habr"]


class GeekjobSource(WebSource):
    platform: Literal["geekjob"]


class GetmatchSource(WebSource):
    platform: Literal["getmatch"]


class HirehiSource(WebSource):
    platform: Literal["hirehi"]


# `telegraph`: telegra.ph articles (spec 005 §3.1), not a platform of a source.
FollowPlatform = Literal[
    "hh", "talanto", "hirify", "rvc", "habr", "geekjob", "getmatch", "hirehi", "telegraph"
]


class TelegramSource(SourceBase):
    platform: Literal["telegram"]
    url: str
    # Spec 005: a post linking to one vacancy of these platforms (or to one telegra.ph article)
    # takes its data from there.
    follow_links: list[FollowPlatform] = []

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        parse_telegram_link(v)  # InvalidTelegramLink is a ValueError: reported per field
        return v.strip()


SourceConfig = Annotated[
    HhSource
    | TalantoSource
    | HirifySource
    | RvcSource
    | HabrSource
    | GeekjobSource
    | GetmatchSource
    | HirehiSource
    | TelegramSource,
    Field(discriminator="platform"),
]

PLATFORMS = ("hh", "talanto", "hirify", "rvc", "habr", "geekjob", "getmatch", "hirehi", "telegram")


class FeedReviewConfirm(_Model):
    """Which proposed action kinds wait for the user (spec 052 §6.2)."""

    hide: bool = True
    priority: bool = True
    notes: bool = True
    delete: bool = True
    metadata: bool = True


class FeedReviewSettings(_Model):
    """The feed review run: one limit, reviewed marks, the tailoring policy, confirmation."""

    max_items: int = Field(50, ge=1, le=500)
    skip_reviewed: bool = True
    no_tailor_platforms: list[str] = Field(default_factory=lambda: ["hh"])
    confirm: FeedReviewConfirm = FeedReviewConfirm()

    @field_validator("no_tailor_platforms")
    @classmethod
    def _platforms(cls, value: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(v.strip() for v in value))
        if any(not v for v in cleaned):
            raise ValueError("no_tailor_platforms: пустая платформа")
        unknown = [v for v in cleaned if v not in PLATFORMS]
        if unknown:
            raise ValueError(f"no_tailor_platforms: неизвестные платформы {', '.join(unknown)}")
        return cleaned


class Settings(_Model):
    keywords: list[str] = Field(min_length=1)
    exclude_keywords: list[str] = []
    default_schedule: Schedule = "2h"
    # Each next run is shifted by a random value in [-jitter, +jitter] (spec §6); none by default.
    schedule_jitter: Duration | None = None
    # Vacancies published earlier than now - max_age are never collected (spec §6).
    max_age: Duration = "30d"
    initial_max_items: int = Field(500, ge=1)
    # Crawl pace (spec §6.0); each can be overridden per source.
    request_delay: RequestDelay = (1.5, 4.0)
    max_items_per_run: int = Field(300, ge=1)
    # Block analytics counters only; off by default (spec 003 §4).
    block_resources: bool = False
    dedup: DedupSettings = DedupSettings()
    notifications: NotificationSettings = NotificationSettings()
    worker: WorkerSettings = WorkerSettings()
    collection: CollectionSettings = CollectionSettings()
    # Days of the apply deadline, the goal and the stats are calendar days here (spec 014 §2).
    timezone: TimeZone = "Europe/Moscow"
    applications: ApplicationSettings = ApplicationSettings()
    analyst: AnalystSettings = AnalystSettings()
    ranking: RankingSettings = RankingSettings()
    interview: InterviewSettings = InterviewSettings()
    feed_review: FeedReviewSettings = FeedReviewSettings()
    hiding: HidingSettings = HidingSettings()
    vacancy_language: VacancyLanguageSettings = VacancyLanguageSettings()
    sources: list[SourceConfig] = []

    @field_validator("keywords", "exclude_keywords")
    @classmethod
    def _strip_keywords(cls, v: list[str]) -> list[str]:
        cleaned = [k.strip() for k in v]
        if any(not k for k in cleaned):
            raise ValueError("keywords must not be empty strings")
        return cleaned

    @model_validator(mode="after")
    def _jitter_below_interval(self) -> "Settings":
        for source in self.sources:
            interval = schedule_interval(self.schedule_for(source))
            if interval is not None and self.jitter_for(source) >= interval:
                raise ValueError(
                    f"source {source.id!r}: schedule_jitter must be less than the interval"
                )
        return self

    @model_validator(mode="after")
    def _unique_source_ids(self) -> "Settings":
        seen: set[str] = set()
        for source in self.sources:
            if source.id == MANUAL_SOURCE_ID:
                raise ValueError(f"source id {MANUAL_SOURCE_ID!r} is reserved for manual vacancies")
            if source.id in seen:
                raise ValueError(f"duplicate source id {source.id!r}")
            seen.add(source.id)
        return self

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def source(self, source_id: str) -> SourceConfig:
        for source in self.sources:
            if source.id == source_id:
                return source
        raise KeyError(source_id)

    def keywords_for(self, source: SourceBase) -> list[str]:
        base = source.keywords if source.keywords is not None else self.keywords
        return _dedupe([*base, *source.extra_keywords])

    def exclude_keywords_for(self, source: SourceBase) -> list[str]:
        base = (
            source.exclude_keywords
            if source.exclude_keywords is not None
            else self.exclude_keywords
        )
        return _dedupe([*base, *source.extra_exclude_keywords])

    def schedule_for(self, source: SourceBase) -> str:
        return source.schedule or self.default_schedule

    def jitter_for(self, source: SourceBase) -> timedelta:
        jitter = source.schedule_jitter or self.schedule_jitter
        return parse_duration(jitter) if jitter else timedelta(0)

    def max_age_for(self, source: SourceBase) -> timedelta:
        return parse_duration(source.max_age or self.max_age)

    def archive_misses_for(self, source: SourceBase) -> int:
        return source.archive_misses or self.collection.archive_misses

    def recheck_interval(self) -> timedelta:
        return parse_duration(self.collection.recheck_interval)

    def request_delay_for(self, source: SourceBase) -> tuple[float, float]:
        return source.request_delay or self.request_delay

    def max_items_for(self, source: SourceBase, *, first_run: bool) -> int:
        per_run = source.max_items_per_run or self.max_items_per_run
        return min(per_run, self.initial_max_items) if first_run else per_run

    def block_resources_for(self, source: SourceBase) -> bool:
        return self.block_resources if source.block_resources is None else source.block_resources


def _dedupe(items: list[Any]) -> list[Any]:
    return list(dict.fromkeys(items))
