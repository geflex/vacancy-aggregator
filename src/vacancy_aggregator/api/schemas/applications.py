"""Applications and the board (spec 002)."""

from datetime import datetime

from pydantic import BaseModel

from vacancy_aggregator.api.schemas.cv import CvVariantRef
from vacancy_aggregator.api.schemas.vacancies import VacancyItem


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
