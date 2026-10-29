"""Sources, starting runs and run history (spec §6, §8.4)."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import and_, func, select

from vacancy_aggregator.api.deps import SessionDep, SettingsDep, StoreDep
from vacancy_aggregator.api.schemas import (
    EnqueueResult,
    RunOut,
    RunRequest,
    SearchUrl,
    SourceOrder,
    SourceOut,
)
from vacancy_aggregator.config import ConfigError
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.connectors.registry import parse_search_url, search_urls
from vacancy_aggregator.db.models import FeedView, Run, Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain.feed import position_hidden
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.runs.queue import enqueue_runs

router = APIRouter(tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(session: SessionDep, settings: SettingsDep) -> list[SourceOut]:
    await sync_sources(session, settings)
    configured = {s.id: s for s in settings.sources}
    # Hidden vacancies are not counted (spec §8.1), but still keep the manual source listed.
    totals: dict[str, int] = {}
    with_vacancies: set[str] = set()
    for source_id, hidden, count in await session.execute(
        select(Vacancy.source_id, VacancyGroup.hidden, func.count())
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .group_by(Vacancy.source_id, VacancyGroup.hidden)
    ):
        with_vacancies.add(source_id)
        if not hidden:
            totals[source_id] = count
    new_counts = dict(
        (
            await session.execute(
                select(Vacancy.source_id, func.count())
                .outerjoin(FeedView, FeedView.feed_key == func.concat("source:", Vacancy.source_id))
                .where(
                    position_hidden().is_(False),
                    (FeedView.last_viewed_at.is_(None))
                    | (Vacancy.first_seen_at > FeedView.last_viewed_at),
                )
                .group_by(Vacancy.source_id)
            )
        ).all()
    )
    # One-vacancy refreshes are not runs of the source (spec §8.3).
    latest = (
        select(Run.source_id, func.max(Run.id).label("id"))
        .where(Run.vacancy_id.is_(None))
        .group_by(Run.source_id)
        .subquery()
    )
    last_runs = {
        r.source_id: r
        for r in await session.scalars(select(Run).join(latest, and_(Run.id == latest.c.id)))
    }
    running = set(
        await session.scalars(
            select(Run.source_id).where(
                Run.status.in_(("queued", "running")), Run.vacancy_id.is_(None)
            )
        )
    )
    result = []
    # Manual vacancies first (the user's own), then the YAML order, then sources removed from YAML.
    order = {MANUAL_SOURCE_ID: -1, **{sid: i for i, sid in enumerate(configured)}}
    for source in sorted(
        await session.scalars(select(Source)), key=lambda s: order.get(s.id, 10**6)
    ):
        if source.id == MANUAL_SOURCE_ID and source.id not in with_vacancies:
            continue  # shown once something was created by hand (spec §5.5)
        cfg = configured.get(source.id)
        last = last_runs.get(source.id)
        result.append(
            SourceOut(
                id=source.id,
                name=source.name,
                platform=source.platform,
                enabled=source.enabled,
                in_config=cfg is not None,
                schedule=settings.schedule_for(cfg) if cfg else None,
                url=getattr(cfg, "url", None),
                search_urls=[SearchUrl(label=lb, url=u) for lb, u in search_urls(cfg)]
                if cfg
                else [],
                total=totals.get(source.id, 0),
                new_count=new_counts.get(source.id, 0),
                last_run=RunOut.model_validate(last) if last else None,
                running=source.id in running,
            )
        )
    return result


@router.put("/sources/order", status_code=204)
async def reorder_sources(store: StoreDep, body: SourceOrder) -> None:
    """Drag-and-drop in the sidebar: reorders `sources` in settings.yaml (spec §8.1)."""
    try:
        store.reorder_sources(body.ids)
    except ConfigError as exc:
        detail = {"message": "settings.yaml не сохранён", "errors": exc.errors}
        raise HTTPException(422, detail) from exc


@router.post("/sources/{source_id}/runs", response_model=EnqueueResult)
async def run_source(session: SessionDep, settings: SettingsDep, source_id: str) -> EnqueueResult:
    try:
        settings.source(source_id)
    except KeyError:
        raise HTTPException(404, f"source {source_id!r} is not in settings.yaml") from None
    await sync_sources(session, settings)
    result = await enqueue_runs(session, [source_id])
    return EnqueueResult(batch_id=result.batch_id, queued=result.queued, busy=result.busy)


@router.post("/runs", response_model=EnqueueResult)
async def run_many(session: SessionDep, settings: SettingsDep, body: RunRequest) -> EnqueueResult:
    ids = body.source_ids or [s.id for s in settings.sources if s.enabled]
    unknown = [i for i in ids if i not in {s.id for s in settings.sources}]
    if unknown:
        raise HTTPException(404, f"unknown sources: {', '.join(unknown)}")
    await sync_sources(session, settings)
    result = await enqueue_runs(session, ids)
    return EnqueueResult(batch_id=result.batch_id, queued=result.queued, busy=result.busy)


@router.get("/search-url/params")
async def search_url_params(platform: str, url: str) -> dict[str, Any]:
    """Search params of a pasted search page URL, for the source params editor (spec §8.5)."""
    try:
        return parse_search_url(platform, url)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(session: SessionDep, run_id: int) -> Run:
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    session: SessionDep,
    source_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[Run]:
    stmt = select(Run).order_by(Run.id.desc()).limit(limit)
    if source_id:
        stmt = stmt.where(Run.source_id == source_id)
    return list(await session.scalars(stmt))
