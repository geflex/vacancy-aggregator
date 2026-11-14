"""Shared position data, deletion, bulk actions, refresh (spec 001 §5.4, §8.3)."""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException

from vacancy_aggregator.api.deps import (
    ResumesDep,
    SessionDep,
    SettingsDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.routes.vacancies._common import _delete_files, _ranked_filters
from vacancy_aggregator.api.routes.vacancies.card import _detail, _get
from vacancy_aggregator.api.schemas import (
    BulkDeleteRequest,
    BulkHideRequest,
    CountResult,
    RunOut,
    VacancyDetail,
    VacancyPatch,
)
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import (
    Run,
)
from vacancy_aggregator.domain import (
    groups,
    vacancy_views,
)
from vacancy_aggregator.domain.cv_library import release
from vacancy_aggregator.domain.deletion import delete_vacancies, released_by
from vacancy_aggregator.matching.query import QuerySyntaxError
from vacancy_aggregator.runs.by_link import (
    refresh_link,
)
from vacancy_aggregator.runs.refresh import RefreshError, enqueue_refresh

router = APIRouter(tags=["vacancies"])


@router.patch("/vacancies/{vacancy_id}", response_model=VacancyDetail)
async def patch_vacancy(session: SessionDep, vacancy_id: int, body: VacancyPatch) -> VacancyDetail:
    vacancy = await _get(session, vacancy_id)
    values: dict[str, Any] = {}
    if body.hidden is not None:
        values["hidden"] = body.hidden
    if "priority" in body.model_fields_set:
        values["priority"] = body.priority
    if body.notes is not None:
        values["notes"] = body.notes
    if body.hide_reasons is not None:
        values["hide_reasons"] = body.hide_reasons
    await groups.share(session, vacancy, **values)  # the whole group (spec 002 §3 p.8)
    return await _detail(session, vacancy)


@router.post("/vacancies/{vacancy_id}/keep", response_model=VacancyDetail)
async def keep_returned(session: SessionDep, vacancy_id: int) -> VacancyDetail:
    """«Оставить»: drop the mark «returned» of the position (spec 029 §4.3)."""
    vacancy = await _get(session, vacancy_id)
    await groups.keep(session, vacancy)
    return await _detail(session, vacancy)


@router.delete("/vacancies/{vacancy_id}", status_code=204)
async def delete_vacancy(
    session: SessionDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
    vacancy_id: int,
    exclude: bool = True,
) -> None:
    """`exclude=false`: no exclusion record, the vacancy may be collected again (spec §5.4)."""
    await _get(session, vacancy_id)
    released = await released_by(session, [vacancy_id])
    await delete_vacancies(session, [vacancy_id], exclude=exclude)
    paths = await release(session, released)
    tasks.add_task(_delete_files, resumes, paths)  # after the transaction is committed


@router.post("/vacancies/delete", response_model=CountResult)
async def bulk_delete(
    session: SessionDep,
    settings: SettingsDep,
    store: SkillStoreDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
    body: BulkDeleteRequest,
) -> CountResult:
    """Delete everything matching the filters; `dry_run` only counts (for the confirmation)."""
    filters, _, _ = await _ranked_filters(session, settings, store, body.filters)
    try:
        ids = await vacancy_views.matching_ids(session, filters, body.whole_groups)
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    released = await released_by(session, ids)
    if body.dry_run:
        return CountResult(count=len(ids), applications=released.count)
    count = await delete_vacancies(session, ids, exclude=body.exclude)
    tasks.add_task(_delete_files, resumes, await release(session, released))
    return CountResult(count=count, applications=released.count)


@router.post("/vacancies/hide", response_model=CountResult)
async def bulk_hide(
    session: SessionDep, settings: SettingsDep, store: SkillStoreDep, body: BulkHideRequest
) -> CountResult:
    """Hide the positions of everything matching the filters (spec §8.3); `dry_run` only counts.

    Hiding belongs to the position, so a whole group is hidden; hidden ones are left as they are.
    """
    filters, _, _ = await _ranked_filters(session, settings, store, body.filters)
    try:
        count = await vacancy_views.hide_matching(
            session, filters, dry_run=body.dry_run, reasons=body.hide_reasons
        )
    except QuerySyntaxError as exc:
        raise HTTPException(422, f"Ошибка в поисковом запросе: {exc}") from exc
    return CountResult(count=count)


@router.post("/vacancies/{vacancy_id}/refresh", response_model=RunOut, status_code=202)
async def refresh(session: SessionDep, settings: SettingsDep, vacancy_id: int) -> Run:
    """Queue a refresh of this vacancy from its platform (spec §8.3); poll `/runs/{id}`."""
    vacancy = await _get(session, vacancy_id)
    if vacancy.source_id == MANUAL_SOURCE_ID and refresh_link(vacancy) is None:
        raise HTTPException(409, "вакансия создана вручную — обновлять её неоткуда")
    try:
        return await enqueue_refresh(session, vacancy, settings)
    except RefreshError as exc:
        raise HTTPException(409, str(exc)) from exc
