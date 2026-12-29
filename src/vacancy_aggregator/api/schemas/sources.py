"""Sources, runs, settings, exclusions, the field catalog and facets (spec 001 §5.4, §6, §8)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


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
    hidden_language: int = 0  # spec 030 §7, §8
    deleted_language: int = 0
    error: str | None
    vacancy_id: int | None = None  # a one-vacancy refresh (spec §8.3)
    interrupted_at: datetime | None = None  # spec 040: the process died mid-run
    recovery_of_id: int | None = None  # spec 040: the recovery run of an interrupted one

    model_config = {"from_attributes": True}


class SearchUrl(BaseModel):
    label: str
    url: str


class SourceOut(BaseModel):
    has_connector: bool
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
    reason: str = "manual"  # manual | language (spec 030 §8)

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


class YamlFileOut(BaseModel):
    """A config file besides settings.yaml, as text — the settings' YAML tab (spec 001 §8.5)."""

    name: str  # llm | skills | specializations | places
    path: str
    raw: str
    version: str
    errors: list[str] = []  # the file's own errors: the last valid version is in use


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
