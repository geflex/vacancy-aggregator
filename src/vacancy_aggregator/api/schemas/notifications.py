"""Run lists, notification preview and test sending (spec 039 §8, 041 §5)."""

from typing import Literal

from pydantic import BaseModel

from vacancy_aggregator.notify.template import DEFAULT_SAMPLE, SyntheticSample


class RunVacancyOut(BaseModel):
    vacancy_id: int | None
    title: str
    url: str | None
    company: str | None
    salary: str | None
    auto_linked: bool
    deleted: bool  # the vacancy is gone; the snapshot stays (spec 039 §8)
    position: int

    model_config = {"from_attributes": True}


class RunVacanciesOut(BaseModel):
    new: list[RunVacancyOut] = []
    updated: list[RunVacancyOut] = []
    returned: list[RunVacancyOut] = []

    model_config = {"from_attributes": True}


class NotificationPreviewRequest(BaseModel):
    template: str  # the draft, not the saved settings
    run_id: int | None = None
    kind: Literal["run", "digest"] = "run"
    sample: SyntheticSample = DEFAULT_SAMPLE  # used without a run (spec 041 §5)


class NotificationPreviewOut(BaseModel):
    text: str | None = None
    error: str | None = None


class NotificationTestOut(BaseModel):
    sent: bool = False
    empty: bool = False
    error: str | None = None


class NotificationTemplateOut(BaseModel):
    template: str
