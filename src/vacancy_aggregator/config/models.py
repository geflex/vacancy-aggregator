"""Pydantic models of `config/settings.yaml` (spec §9)."""

import re
from datetime import timedelta
from typing import Annotated, Any, Literal

from apscheduler.triggers.cron import CronTrigger
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

_DURATION_RE = re.compile(r"^(\d+)\s*([smhdw])$")
_DURATION_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_SOURCE_ID_RE = r"^[a-z0-9][a-z0-9_-]*$"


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


class DedupSettings(_Model):
    similarity_threshold: float = Field(0.6, ge=0, le=1)
    max_candidates: int = Field(20, ge=1, le=200)


class NotificationSettings(_Model):
    enabled: bool = False
    chat_id: int | str | None = None
    mode: Literal["always", "changes", "errors"] = "changes"
    max_items: int = Field(10, ge=0, le=50)
    notify_manual_runs: bool = True

    @model_validator(mode="after")
    def _chat_required(self) -> "NotificationSettings":
        if self.enabled and self.chat_id is None:
            raise ValueError("notifications.chat_id is required when notifications are enabled")
        return self


class WorkerSettings(_Model):
    concurrency: int = Field(2, ge=1, le=8)


class SourceBase(_Model):
    id: str = Field(pattern=_SOURCE_ID_RE)
    name: str | None = None
    enabled: bool = True
    schedule: Schedule | None = None
    max_age: Duration | None = None
    # `keywords` replaces the global list, `extra_keywords` extends it (spec §4).
    keywords: list[str] | None = None
    extra_keywords: list[str] = []
    exclude_keywords: list[str] | None = None
    extra_exclude_keywords: list[str] = []


class WebParams(BaseModel):
    """Platform search parameters, passed to the search as is."""

    model_config = ConfigDict(extra="allow")


class HhParams(WebParams):
    mode: Literal["scrape", "api"] = "scrape"


class HhSource(SourceBase):
    platform: Literal["hh"]
    params: HhParams = HhParams()


class TalantoSource(SourceBase):
    platform: Literal["talanto"]
    params: WebParams = WebParams()


class HirifySource(SourceBase):
    platform: Literal["hirify"]
    params: WebParams = WebParams()


class RvcSource(SourceBase):
    platform: Literal["rvc"]
    params: WebParams = WebParams()


class TelegramSource(SourceBase):
    platform: Literal["telegram"]
    url: str
    # Recent posts are re-read every run to pick up edits (plan §4.5).
    edit_window: Duration = "3d"

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        from vacancy_aggregator.connectors.telegram_links import parse_telegram_link

        parse_telegram_link(v)  # InvalidTelegramLink is a ValueError: reported per field
        return v.strip()


SourceConfig = Annotated[
    HhSource | TalantoSource | HirifySource | RvcSource | TelegramSource,
    Field(discriminator="platform"),
]

PLATFORMS = ("hh", "talanto", "hirify", "rvc", "telegram")


class Settings(_Model):
    keywords: list[str] = Field(min_length=1)
    exclude_keywords: list[str] = []
    default_schedule: Schedule = "2h"
    # Vacancies published earlier than now - max_age are never collected (spec §6).
    max_age: Duration = "30d"
    initial_max_items: int = Field(500, ge=1)
    dedup: DedupSettings = DedupSettings()
    notifications: NotificationSettings = NotificationSettings()
    worker: WorkerSettings = WorkerSettings()
    sources: list[SourceConfig] = []

    @field_validator("keywords", "exclude_keywords")
    @classmethod
    def _strip_keywords(cls, v: list[str]) -> list[str]:
        cleaned = [k.strip() for k in v]
        if any(not k for k in cleaned):
            raise ValueError("keywords must not be empty strings")
        return cleaned

    @model_validator(mode="after")
    def _unique_source_ids(self) -> "Settings":
        seen: set[str] = set()
        for source in self.sources:
            if source.id in seen:
                raise ValueError(f"duplicate source id {source.id!r}")
            seen.add(source.id)
        return self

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

    def max_age_for(self, source: SourceBase) -> timedelta:
        return parse_duration(source.max_age or self.max_age)


def _dedupe(items: list[Any]) -> list[Any]:
    return list(dict.fromkeys(items))
