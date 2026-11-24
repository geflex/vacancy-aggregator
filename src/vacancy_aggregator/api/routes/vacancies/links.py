"""Similar vacancies, linking duplicates, dedup status (spec 004, 006)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from vacancy_aggregator.api.deps import (
    SessionDep,
    SettingsDep,
)
from vacancy_aggregator.api.routes.vacancies._common import _items
from vacancy_aggregator.api.routes.vacancies.card import _detail, _get
from vacancy_aggregator.api.schemas import (
    DedupPreview,
    DedupStatus,
    DuplicatesCounts,
    LinkRequest,
    SimilarItem,
    SkillSimilarItem,
    VacancyDetail,
    VacancyDuplicates,
)
from vacancy_aggregator.domain import (
    autolink,
    groups,
    vacancy_views,
)
from vacancy_aggregator.domain import duplicates as duplicate_candidates
from vacancy_aggregator.similarity.search import (
    find_similar,
)

router = APIRouter(tags=["vacancies"])


@router.get("/vacancies/{vacancy_id}/similar", response_model=list[SimilarItem])
async def similar(
    session: SessionDep,
    settings: SettingsDep,
    vacancy_id: int,
    threshold: Annotated[float | None, Query(ge=0, le=1)] = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
) -> list[SimilarItem]:
    await _get(session, vacancy_id)
    found = await find_similar(
        session,
        vacancy_id,
        threshold=settings.dedup.similarity_threshold if threshold is None else threshold,
        limit=limit or settings.dedup.max_candidates,
        dedup=settings.dedup,
    )
    by_id = await vacancy_views.vacancies_by_id(session, [s.vacancy_id for s in found])
    items = {i.id: i for i in await _items(session, list(by_id.values()))}
    return [SimilarItem(vacancy=items[s.vacancy_id], similarity=s.similarity) for s in found]


@router.get("/vacancies/{vacancy_id}/duplicates", response_model=VacancyDuplicates)
async def duplicates(
    session: SessionDep,
    settings: SettingsDep,
    vacancy_id: int,
    text_threshold: Annotated[float | None, Query(ge=0, le=1)] = None,
    skills_threshold: Annotated[float | None, Query(ge=0, le=1)] = None,
    skip_other_grade: bool | None = None,
    skip_other_role: bool | None = None,
) -> VacancyDuplicates:
    """The duplicates tab and the counters in one answer (spec 042 §6)."""
    vacancy = await _get(session, vacancy_id)
    found = await duplicate_candidates.find(
        session,
        vacancy,
        settings.dedup,
        text_threshold=(
            settings.dedup.similarity_threshold if text_threshold is None else text_threshold
        ),
        skills_threshold=(
            settings.dedup.skills_threshold if skills_threshold is None else skills_threshold
        ),
        skip_other_grade=(
            settings.dedup.skills_exclude_other_grade
            if skip_other_grade is None
            else skip_other_grade
        ),
        skip_other_role=(
            settings.dedup.skills_exclude_other_role if skip_other_role is None else skip_other_role
        ),
    )
    by_id = await vacancy_views.vacancies_by_id(
        session, [s.vacancy_id for s in found.text] + [s.vacancy_id for s in found.skills]
    )
    items = {i.id: i for i in await _items(session, list(by_id.values()))}
    return VacancyDuplicates(
        counts=DuplicatesCounts(
            linked=found.counts.linked,
            pending=found.counts.pending,
            text=found.counts.text,
            skills=found.counts.skills,
        ),
        text=[
            SimilarItem(vacancy=items[s.vacancy_id], similarity=s.similarity) for s in found.text
        ],
        skills=[
            SkillSimilarItem(
                vacancy=items[s.vacancy_id], similarity=s.similarity, common=list(s.common)
            )
            for s in found.skills
        ],
        text_stale=found.text_stale,
    )


@router.post("/vacancies/{vacancy_id}/links", response_model=VacancyDetail)
async def link(session: SessionDep, vacancy_id: int, body: LinkRequest) -> VacancyDetail:
    try:
        await groups.link(session, vacancy_id, body.other_id)
    except groups.GroupConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except groups.GroupError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _detail(session, await _get(session, vacancy_id))


@router.delete("/vacancies/{vacancy_id}/group", response_model=VacancyDetail)
async def unlink(session: SessionDep, vacancy_id: int, keep_values: bool = False) -> VacancyDetail:
    """`keep_values`: the position's resolved values become the vacancy's overrides (006 §2.1)."""
    try:
        await groups.unlink(session, vacancy_id, keep_values=keep_values)
    except groups.GroupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/vacancies/{vacancy_id}/link/confirm", response_model=VacancyDetail)
async def confirm_link(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    """An unconfirmed auto link becomes like a manual one (spec 004 §3.4)."""
    await _get(session, vacancy_id)
    await groups.confirm(session, vacancy_id)
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/vacancies/{vacancy_id}/link/reject", response_model=VacancyDetail)
async def reject_link(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    """«Не дубль»: out of the group, own data back, never auto-linked with it again."""
    await _get(session, vacancy_id)
    await groups.unlink(session, vacancy_id)
    return await _detail(session, await _get(session, vacancy_id))


@router.post("/groups/{group_id}/confirm", status_code=204)
async def confirm_group(session: SessionDep, group_id: int) -> None:
    await groups.confirm_group(session, group_id)


@router.get("/dedup/status", response_model=DedupStatus)
async def dedup_status(
    session: SessionDep, settings: SettingsDep, source_id: str | None = None
) -> DedupStatus:
    """`source_id`: only the groups to confirm that have vacancies of this source (004 §4)."""
    counts = await vacancy_views.dedup_counts(session, settings.dedup, source_id)
    return DedupStatus(pending_groups=counts.pending_groups, stale=counts.stale, total=counts.total)


@router.get("/dedup/preview", response_model=DedupPreview)
async def dedup_preview(
    session: SessionDep,
    threshold: Annotated[float, Query(ge=0, le=1)],
    same_company_only: bool = False,
) -> DedupPreview:
    """How many vacancies auto-linking would link with these settings (by stored pairs)."""
    return DedupPreview(vacancies=await autolink.preview(session, threshold, same_company_only))


@router.post("/groups/{group_id}/canonical", response_model=VacancyDetail)
async def set_canonical(session: SessionDep, group_id: int, body: LinkRequest) -> VacancyDetail:
    """`other_id` is the vacancy to become canonical."""
    try:
        await groups.set_canonical(session, group_id, body.other_id)
    except groups.GroupError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await _detail(session, await _get(session, body.other_id))
