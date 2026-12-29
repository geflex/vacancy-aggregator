"""Helpers shared by the resume routes."""

from typing import Any

from fastapi import HTTPException

from vacancy_aggregator.api.deps import SessionDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import (
    AttachedExternalCv,
    CvProfileOut,
    CvVacancyRef,
    CvVariantDetail,
    CvVariantRef,
    CvVersionRef,
)
from vacancy_aggregator.api.schemas.cv import CvPurposePatch
from vacancy_aggregator.cv.edits import summarize as summarize_edits
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.resolve import Resolution
from vacancy_aggregator.db.models import CvVariant, ExternalCv
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_library
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.cv.purpose import SpecializationChange
from vacancy_aggregator.skills import Registry


def specialization_change(
    body: CvPurposePatch, store: SpecializationStoreDep
) -> SpecializationChange | None:
    if "specializations" not in body.model_fields_set:
        return None
    return SpecializationChange(body.specializations, store.load().names)


def http_error(exc: CvError) -> HTTPException:
    if exc.errors or exc.code:
        body: dict[str, Any] = {"message": str(exc), "errors": exc.errors}
        if exc.code:
            body["code"] = exc.code
        return HTTPException(exc.status, body)
    return HTTPException(exc.status, str(exc))


def _profile_out(row: Any) -> CvProfileOut:
    """Through the model: a document stored before new fields gets their defaults."""
    document = Profile.model_validate(row.document).model_dump(mode="json")
    return CvProfileOut(document=document, version=row.version, updated_at=row.updated_at)


async def _vacancy_refs(session: SessionDep, ids: set[int]) -> dict[int, CvVacancyRef]:
    rows = await domain.vacancies_by_ids(session, ids)
    return {
        v.id: CvVacancyRef(
            id=v.id,
            title=v.effective_title,
            company=str(v.effective_metadata.get("company") or "") or None,
        )
        for v in rows
    }


def _cv_variant_out(
    variant: CvVariant,
    resolution: Resolution,
    vacancies: dict[int, CvVacancyRef],
    external_cvs: list[ExternalCv],
) -> dict[str, Any]:
    return {
        "id": variant.id,
        "name": variant.name,
        "note": variant.note,
        "specializations": variant.specializations,
        "parent_id": variant.parent_id,
        "vacancy": vacancies.get(variant.vacancy_id) if variant.vacancy_id else None,
        "lang": resolution.cv.lang,
        "updated_at": variant.updated_at,
        "errors": len(resolution.errors),
        "warnings": len(resolution.issues) - len(resolution.errors),
        "external_cvs": [
            AttachedExternalCv(id=cv.id, platform=cv.platform, name=cv.name) for cv in external_cvs
        ],
    }


def _version_ref(version: Any) -> CvVersionRef | None:
    if version is None:
        return None
    return CvVersionRef(id=version.id, number=version.number, created_at=version.created_at)


# TODO: rename to `_cv_variant_detail`
async def _detail(session: SessionDep, variant: CvVariant, registry: Registry) -> CvVariantDetail:
    bases = await domain.Bases(session).load()
    base = await bases.of(variant)
    _, _, resolution = await domain.resolve_variant(session, variant, registry, bases=bases)
    vacancies = await _vacancy_refs(session, {variant.vacancy_id} if variant.vacancy_id else set())
    snapshot = base.snapshot
    edits = summarize_edits(variant.overrides, base.profile)
    external_cvs = await cv_library.list_external_cvs(session, variant_id=variant.id)
    return CvVariantDetail(
        **_cv_variant_out(variant, resolution, vacancies, external_cvs=external_cvs),
        own=variant.overrides,
        inherited=base.inherited,
        resolution=resolution.model_dump(),
        parent_snapshot=CvVariantRef(id=snapshot.id, name=snapshot.name) if snapshot else None,
        root_id=base.root.id,
        profile_version=_version_ref(base.version),
        profile=base.profile.model_dump(mode="json") if base.version else None,
        edits=edits.count,
        edits_summary=edits.summary,
    )


async def _variant(session: SessionDep, variant_id: int) -> CvVariant:
    try:
        return await domain.get_variant(session, variant_id)
    except CvError as exc:
        raise http_error(exc) from exc
