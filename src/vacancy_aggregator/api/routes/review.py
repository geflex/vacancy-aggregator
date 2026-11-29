"""The decisions queue: all review runs as one screen (spec 054 §5)."""

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from vacancy_aggregator.api.deps import (
    PlaceStoreDep,
    ResumesDep,
    SessionDep,
    SettingsDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.routes.vacancies._common import _delete_files, _items
from vacancy_aggregator.api.schemas import (
    FeedReviewActionOut,
    ReviewActiveRunOut,
    ReviewApplyIn,
    ReviewApplyOut,
    ReviewApplyResult,
    ReviewFacetsOut,
    ReviewItemOut,
    ReviewListOut,
    ReviewPatch,
    ReviewQuery,
    ReviewRejectIn,
    ReviewRunFacetOut,
    ReviewRunRef,
    ReviewSummaryOut,
)
from vacancy_aggregator.chat.config import FeedReviewSettings
from vacancy_aggregator.db.models import FeedReviewAction, FeedReviewItem
from vacancy_aggregator.domain import skill_match
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.domain.groups import members
from vacancy_aggregator.feed_review import actions, links, queue, store
from vacancy_aggregator.feed_review.target import manual as manual_target
from vacancy_aggregator.feed_review.target import target_data

router = APIRouter(tags=["review"])


def _action_out(row: FeedReviewAction) -> FeedReviewActionOut:
    return FeedReviewActionOut(
        id=row.id,
        kind=row.kind,
        payload=row.payload or {},
        before=row.before,
        status=row.status,
        auto=row.auto,
        error=row.error,
        applied_at=row.applied_at,
    )


def _item_out(
    item: FeedReviewItem,
    rows: list[FeedReviewAction],
    run_id: int,
    run_thread_id: int,
    run_title: str,
    *,
    vacancy: Any = None,
    outcome: str | None = None,
    decision_kind: str | None = None,
    tailor_allowed: bool = True,
) -> ReviewItemOut:
    return ReviewItemOut(
        id=item.id,
        run=ReviewRunRef(id=run_id, thread_id=run_thread_id, title=run_title),
        position_id=item.position_id,
        target_vacancy_id=item.target_vacancy_id,
        outcome=outcome or queue.outcome(item.state, rows),
        decision_kind=decision_kind or queue.decision_kind(item.state, rows),
        snapshot=item.snapshot or {},
        notes=item.snapshot.get("notes") or "",
        priority=item.snapshot.get("priority"),
        decision=item.decision,
        triage=item.triage,
        state=item.state,
        waiting_for=item.waiting_for,
        waiting_ref=item.waiting_ref,
        cv_variant_id=item.cv_variant_id,
        adaptation_id=item.adaptation_id,
        generation_id=item.generation_id,
        error=item.error,
        created_at=item.created_at,
        updated_at=item.updated_at,
        actions=[_action_out(row) for row in rows],
        vacancy=vacancy,
        tailor_allowed=tailor_allowed,
    )


def _facets_out(facets: queue.Facets) -> ReviewFacetsOut:
    return ReviewFacetsOut(
        status=facets.status,
        decisions=facets.decisions,
        runs=[
            ReviewRunFacetOut(id=r.id, thread_id=r.thread_id, title=r.title, count=r.count)
            for r in facets.runs
        ],
        summary=ReviewSummaryOut(
            total=facets.summary.total,
            awaiting=facets.summary.awaiting,
            applied=facets.summary.applied,
            rejected=facets.summary.rejected,
            other=facets.summary.other,
        ),
        pending=facets.pending,
        total=facets.total,
    )


def _tailor_allowed(item: FeedReviewItem, run: Any) -> bool:
    config = FeedReviewSettings.model_validate(run.settings or {})
    platform = (item.snapshot or {}).get("target", {}).get("platform")
    return links.tailor_allowed(platform, config)


def _deps(skills: Any, specializations: Any, places: Any) -> actions.Deps:
    return actions.Deps(
        registry=skills.load(),
        specializations=specializations.load(),
        places=places.load(),
    )


@router.get("/reviews", response_model=ReviewListOut)
async def list_reviews(
    session: SessionDep,
    settings: SettingsDep,
    skills: SkillStoreDep,
    query: Annotated[ReviewQuery, Query()],
) -> ReviewListOut:
    mine = await ranking_experience(session, skills.load(), None, None)
    floor = skill_match.match_floor(settings)
    page = await queue.queue(
        session,
        status=query.status,
        decision=query.decision,
        run_id=query.run_id,
        sort=query.sort,
        prio=query.prio,
        order=query.order,
        limit=query.limit,
        offset=query.offset,
        mine=mine,
        floor=floor,
    )
    vacancies = [row.vacancy for row in page.items if row.vacancy is not None]
    shown = await _items(
        session,
        vacancies,
        matches={
            row.vacancy.id: row.match
            for row in page.items
            if row.vacancy is not None and row.match is not None
        },
    )
    by_id = {item.id: item for item in shown}
    items = []
    for row in page.items:
        vacancy = row.vacancy
        shown_vacancy = by_id.get(vacancy.id) if vacancy is not None else None
        config = FeedReviewSettings.model_validate(row.run.settings or {})
        platform = (row.item.snapshot or {}).get("target", {}).get("platform") or (
            shown_vacancy.platform if shown_vacancy is not None else None
        )
        items.append(
            _item_out(
                row.item,
                row.actions,
                row.run.id,
                row.run.thread_id,
                row.run_title,
                vacancy=shown_vacancy,
                outcome=row.outcome,
                decision_kind=row.decision_kind,
                tailor_allowed=links.tailor_allowed(platform, config),
            )
        )
    return ReviewListOut(
        items=items,
        facets=_facets_out(page.facets),
        total=page.total,
        active_runs=[
            ReviewActiveRunOut(id=run.id, title=run.title, status=run.status, counts=run.counts)
            for run in page.active_runs
        ],
    )


async def _item_by_id(session: Any, item_id: int) -> FeedReviewItem:
    try:
        return await store.get_item_by_id(session, item_id)
    except store.ItemNotFound as exc:
        raise HTTPException(404, "пункт разбора не найден") from exc


@router.patch("/reviews/items/{item_id}", response_model=ReviewItemOut)
async def patch_item(
    session: SessionDep,
    item_id: int,
    body: ReviewPatch,
) -> ReviewItemOut:
    item = await _item_by_id(session, item_id)
    if item.state in ("applied", "skipped"):
        raise HTTPException(409, "пункт уже завершён")
    fields = body.changed()
    if "target_vacancy_id" in fields:
        target = body.target_vacancy_id
        if target is None:
            raise HTTPException(422, "цель отклика не выбрана")
        group_members = await members(session, item.position_id)
        vacancy = next((v for v in group_members if v.id == target), None)
        if vacancy is None:
            raise HTTPException(422, "вакансия цели не входит в позицию")
        item.target_vacancy_id = target
        item.target_reason = "manual"
        source = await store.get_source(session, vacancy.source_id)
        data = dict(item.snapshot or {})
        contacts = data.get("contacts") or []
        found = manual_target(
            group_members,
            {vacancy.source_id: source} if source is not None else {},
            target,
        )
        data["target"] = target_data(found, contacts)
        item.snapshot = data
    if "cv_variant_id" in fields:
        item.cv_variant_id = body.cv_variant_id
    if "note" in fields:
        note = (body.note or "").strip()
        current = [
            action
            for action in await store.actions(session, item.id)
            if action.kind == "note" and action.status == "pending"
        ]
        if note:
            if current:
                for action in current:
                    action.payload = {**(action.payload or {}), "note": note}
            else:
                await actions.propose(session, item, "note", {"note": note})
        else:
            for action in current:
                action.status = "rejected"
    if "priority" in fields and body.priority is not None:
        await actions.propose(session, item, "priority", {"priority": body.priority})
    if "hide_reasons" in fields and body.hide_reasons:
        await actions.propose(session, item, "hide", {"hide_reasons": body.hide_reasons})
    if "delete_exclude" in fields and body.delete_exclude is not None:
        for action in await store.actions(session, item.id):
            if action.kind == "delete" and action.status == "pending":
                action.payload = {**(action.payload or {}), "exclude": body.delete_exclude}
    await store.flush(session)
    run = await store.get_run(session, item.run_id)
    await store.refresh_counts(session, run)
    return _item_out(
        item,
        await store.actions(session, item.id),
        item.run_id,
        run.thread_id,
        await store.run_title(session, item.run_id),
        tailor_allowed=_tailor_allowed(item, run),
    )


async def _bulk_action_ids(
    session: Any,
    *,
    filters: Any,
    action_ids: list[int],
    exclude: list[int] | None = None,
) -> tuple[list[int], list[FeedReviewItem]]:
    if filters is None:
        return action_ids, []
    items = [
        item
        for item in await queue.matching_items(
            session,
            status=filters.status,
            decision=filters.decision,
            run_id=filters.run_id,
        )
        # A pause waits for the adaptation, not for a bulk decision (spec 054 §3.6).
        if item.state != "waiting"
    ]
    ids = await store.pending_action_ids(session, [item.id for item in items], exclude=exclude)
    return ids, items


async def _finish_runs(session: Any, run_ids: set[int]) -> None:
    for run_id in run_ids:
        run = await store.get_run(session, run_id)
        counts = await store.refresh_counts(session, run)
        if (
            run.status == "awaiting_user"
            and not counts.get("pending")
            and not await store.waiting_exists(session, run_id)
        ):
            await store.status(session, run, "done")


@router.post("/reviews/apply", response_model=ReviewApplyOut)
async def apply_actions(
    session: SessionDep,
    body: ReviewApplyIn,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    places: PlaceStoreDep,
    resumes: ResumesDep,
    tasks: BackgroundTasks,
) -> ReviewApplyOut:
    action_ids, _ = await _bulk_action_ids(
        session,
        filters=body.filters,
        action_ids=body.action_ids,
        exclude=body.excluded_action_ids,
    )
    if not body.exclude:
        for action in await store.actions_by_ids(session, action_ids):
            if action.kind == "delete" and action.status == "pending":
                action.payload = {**(action.payload or {}), "exclude": False}
    results = await actions.apply_many(session, action_ids, _deps(skills, specializations, places))
    paths = [path for result in results for path in result.paths]
    if paths:
        tasks.add_task(_delete_files, resumes, paths)
    await _finish_runs(session, await store.run_ids_for_actions(session, action_ids))
    await store.flush(session)
    return ReviewApplyOut(
        results=[
            ReviewApplyResult(action_id=r.action_id, status=r.status, error=r.error)
            for r in results
        ]
    )


@router.post("/reviews/reject", response_model=ReviewApplyOut)
async def reject_actions(session: SessionDep, body: ReviewRejectIn) -> ReviewApplyOut:
    action_ids, items = await _bulk_action_ids(
        session, filters=body.filters, action_ids=body.action_ids
    )
    skip_ids = set(body.item_ids)
    if body.filters is not None:
        skip_ids.update(item.id for item in items)
    # Only items that never had an action are closed with «Пропустить»; rejected ones stay rejected.
    with_actions = await store.item_ids_with_actions(session, list(skip_ids))
    await actions.reject_many(session, action_ids)
    for item_id in skip_ids - with_actions:
        try:
            item = await store.get_item_by_id(session, item_id)
        except store.ItemNotFound:
            continue
        if item.state in ("applied", "waiting"):
            continue
        item.state, item.waiting_for, item.waiting_ref = "skipped", None, None
        await actions.maybe_mark(session, item)
    run_ids = await store.run_ids_for_items(session, list(skip_ids))
    run_ids.update(await store.run_ids_for_actions(session, action_ids))
    await _finish_runs(session, run_ids)
    await store.flush(session)
    return ReviewApplyOut(
        results=[
            ReviewApplyResult(action_id=action_id, status="rejected") for action_id in action_ids
        ]
    )


@router.post("/reviews/items/{item_id}/restore", response_model=ReviewItemOut)
async def restore_item(session: SessionDep, item_id: int) -> ReviewItemOut:
    item = await _item_by_id(session, item_id)
    try:
        await actions.restore_item(session, item)
    except actions.ActionError as exc:
        raise HTTPException(409, str(exc)) from exc
    run = await store.get_run(session, item.run_id)
    await store.refresh_counts(session, run)
    return _item_out(
        item,
        await store.actions(session, item.id),
        item.run_id,
        run.thread_id,
        await store.run_title(session, item.run_id),
        tailor_allowed=_tailor_allowed(item, run),
    )
