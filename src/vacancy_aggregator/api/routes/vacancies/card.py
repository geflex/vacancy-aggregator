"""The vacancy card and its metadata overrides (spec 001 §8.3)."""

from typing import Any

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import (
    Session,
    SessionDep,
    SettingsDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.routes.applications import application_out
from vacancy_aggregator.api.routes.vacancies._common import (
    _application_out,
    _as_list,
    _as_text,
    _items,
    company_fields,
    sanitize_html,
)
from vacancy_aggregator.api.schemas import (
    CvDocumentMatch,
    CvMatchesOut,
    CvSnapshotMatch,
    CvVariantMatch,
    CvVariantRef,
    GroupMember,
    MetadataPatch,
    VacancyDetail,
    VacancyRevisionOut,
)
from vacancy_aggregator.db.models import (
    Vacancy,
)
from vacancy_aggregator.domain import (
    groups,
    position_sync,
    revisions,
    skill_match,
    vacancy_views,
)
from vacancy_aggregator.domain.cv import cv_matches, position_skills
from vacancy_aggregator.domain.source_metadata import canonical_manual_skills
from vacancy_aggregator.domain.vacancies import apply_place
from vacancy_aggregator.domain.vacancies import find as find_vacancy
from vacancy_aggregator.fields import (
    OVERRIDABLE_COLUMNS,
    InvalidFieldValue,
    is_valid_field_name,
    validate_value,
)
from vacancy_aggregator.runs.by_link import (
    refresh_link,
)
from vacancy_aggregator.similarity.search import (
    index_vacancy,
    store_similar,
)

router = APIRouter(tags=["vacancies"])


async def _get(session: Session, vacancy_id: int) -> Vacancy:
    vacancy = await find_vacancy(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "vacancy not found")
    return vacancy


async def _detail(session: Session, vacancy: Vacancy) -> VacancyDetail:
    await vacancy_views.reload(session, vacancy)
    (item,) = await _items(session, [vacancy])
    members: list[GroupMember] = []
    group = await groups.position(session, vacancy)
    if item.group_size > 1:
        sources = await vacancy_views.sources_by_id(session)
        for m in await groups.members(session, vacancy.group_id):
            members.append(
                GroupMember(
                    id=m.id,
                    source_id=m.source_id,
                    source_name=sources[m.source_id].name,
                    title=m.effective_title,
                    url=m.url,
                    published_at=m.published_at,
                    company=_as_text(m.effective_metadata.get("company")),
                    location=_as_list(m.effective_metadata.get("location")),
                    place=_as_list(m.effective_metadata.get("place")),
                    hidden=group.hidden,
                    is_canonical=m.id == group.canonical_vacancy_id,
                    link_pending=m.link_pending,
                    link_score=m.link_score,
                )
            )
    # The card's company is the vacancy's own (spec 021 §4.3), like its metadata (006 §3.4).
    (company,), by_company = await company_fields(
        session, [(vacancy.effective_metadata.get("company"), vacancy.group_id)]
    )
    company_names = []
    if company["company_id"] is not None:
        company_names = await vacancy_views.company_names(session, company["company_id"])
    manual_html = "description_text" in vacancy.manual_metadata
    revisions_count, edited_at = await revisions.summary(session, vacancy.id)
    # The card shows and edits the vacancy's own values; the position's — next to them (006 §3.4).
    return VacancyDetail(
        **(item.model_dump() | {"metadata": vacancy.effective_metadata} | company),
        position_metadata=group.merged,
        company_names=company_names,
        company_applications_list=[
            _application_out(a)
            for a in by_company.get(company["company_id"] or 0, [])
            if a.group_id != vacancy.group_id
        ],
        description_html=None if manual_html else sanitize_html(vacancy.description_html),
        description_text=vacancy.effective_description,
        source_metadata=vacancy.source_metadata,
        manual_metadata=vacancy.manual_metadata,
        metadata_origin=vacancy.metadata_origin,
        filled_previous=vacancy.filled_previous or {},
        platform_title=vacancy.title,
        revisions_count=revisions_count,
        edited_at=edited_at,
        added_by_link=refresh_link(vacancy) is not None,
        platform_description_html=sanitize_html(vacancy.description_html) if manual_html else None,
        platform_description_text=vacancy.description_text if manual_html else None,
        group=members,
        application=await application_out(session, vacancy.id),
        cv_variants=[
            CvVariantRef(id=v.id, name=v.name)
            for v in await vacancy_views.variants_for(session, vacancy.id)
        ],
        followed_url=vacancy.followed_url,
        post_text=(vacancy.raw or {}).get("post", {}).get("description_text")
        if vacancy.followed_url
        else None,
    )


@router.get("/vacancies/{vacancy_id}", response_model=VacancyDetail)
async def get_vacancy(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    return await _detail(session, await _get(session, vacancy_id))


@router.get("/vacancies/{vacancy_id}/revisions", response_model=list[VacancyRevisionOut])
async def get_revisions(session: SessionDep, vacancy_id: int) -> list[VacancyRevisionOut]:
    """What the platform changed in the vacancy, newest first (spec 028 §5)."""
    await _get(session, vacancy_id)
    rows = await revisions.list_revisions(session, vacancy_id)
    return [VacancyRevisionOut.model_validate(r, from_attributes=True) for r in rows]


@router.get("/vacancies/{vacancy_id}/cv-matches", response_model=CvMatchesOut)
async def get_cv_matches(
    session: SessionDep, settings: SettingsDep, store: SkillStoreDep, vacancy_id: int
) -> CvMatchesOut:
    """How the profile and each resume variant match the vacancy (spec 011 §6.6)."""
    vacancy = await _get(session, vacancy_id)
    registry = store.load()
    skills = await position_skills(session, vacancy)
    found = await cv_matches(session, registry, skills, skill_match.match_floor(settings))
    return CvMatchesOut(
        profile=found.profile,
        variants=[CvVariantMatch(variant_id=k, match=m) for k, m in found.variants.items()],
        snapshots=[CvSnapshotMatch(snapshot_id=k, match=m) for k, m in found.snapshots.items()],
        documents=[CvDocumentMatch(document_id=k, match=m) for k, m in found.documents.items()],
    )


@router.patch("/vacancies/{vacancy_id}/metadata", response_model=VacancyDetail)
async def patch_metadata(
    session: SessionDep,
    settings: SettingsDep,
    store: SkillStoreDep,
    vacancy_id: int,
    body: MetadataPatch,
) -> VacancyDetail:
    vacancy = await _get(session, vacancy_id)
    manual: dict[str, Any] = dict(vacancy.manual_metadata)
    try:
        for name, value in body.set.items():
            if not is_valid_field_name(name):
                raise InvalidFieldValue(f"invalid field name {name!r}")
            if value is None and name in OVERRIDABLE_COLUMNS:
                raise InvalidFieldValue(f"{name} cannot be cleared, reset it instead")
            manual[name] = validate_value(name, value)
            if name == "skills":  # canonical names only (spec 007 §3.2, 011 §6.8)
                manual[name] = canonical_manual_skills(manual[name], store.load())
    except InvalidFieldValue as exc:
        raise HTTPException(422, str(exc)) from exc
    for name in body.reset:
        manual.pop(name, None)
    vacancy.manual_metadata = manual  # reassign: JSONB changes are not tracked in place
    if "location" in [*body.set, *body.reset]:  # the derived place follows it (spec 022 §3.3)
        metadata, origin = dict(vacancy.source_metadata), dict(vacancy.metadata_origin)
        apply_place(metadata, origin, manual)
        vacancy.source_metadata, vacancy.metadata_origin = metadata, origin
    position_sync.touch(session, vacancy)
    await position_sync.apply(session)
    if any(name in OVERRIDABLE_COLUMNS for name in [*body.set, *body.reset]):
        await index_vacancy(session, vacancy.id)
        await store_similar(session, vacancy.id, settings.dedup)
    return await _detail(session, vacancy)


@router.delete("/vacancies/{vacancy_id}/metadata/{field}", response_model=VacancyDetail)
async def reset_field(
    session: SessionDep, settings: SettingsDep, store: SkillStoreDep, vacancy_id: int, field: str
) -> VacancyDetail:
    return await patch_metadata(session, settings, store, vacancy_id, MetadataPatch(reset=[field]))
