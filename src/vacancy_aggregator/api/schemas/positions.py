"""Positions and comparison (spec 006)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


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
