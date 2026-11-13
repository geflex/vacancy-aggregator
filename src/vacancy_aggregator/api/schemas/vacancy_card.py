"""The vacancy card and the result of adding by link: they refer to applications, resumes
and runs, so they live apart from the feed models."""

from typing import Any

from pydantic import BaseModel

from vacancy_aggregator.api.schemas.applications import ApplicationOut
from vacancy_aggregator.api.schemas.cv import CvVariantRef
from vacancy_aggregator.api.schemas.sources import RunOut
from vacancy_aggregator.api.schemas.vacancies import CompanyApplication, GroupMember, VacancyItem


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


class ByLinkResult(BaseModel):
    """A queued run, or the vacancy of the page if it is already stored (spec 023 §7)."""

    run: "RunOut | None" = None
    existing: int | None = None
