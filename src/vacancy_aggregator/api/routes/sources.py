"""Sources, starting runs and run history (spec §6, §8.4)."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from vacancy_aggregator.api.deps import SessionDep, SettingsDep, StoreDep
from vacancy_aggregator.api.schemas import (
    EnqueueResult,
    RunOut,
    RunRequest,
    SearchUrl,
    SourceOrder,
    SourceOut,
)
from vacancy_aggregator.config import ConfigError, get_env
from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.connectors.failures import files_for
from vacancy_aggregator.connectors.registry import parse_search_url, search_urls
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.sources import get_run as get_run_of
from vacancy_aggregator.domain.sources import recent_runs, source_stats, sync_sources
from vacancy_aggregator.runs.queue import enqueue_runs

router = APIRouter(tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(session: SessionDep, settings: SettingsDep) -> list[SourceOut]:
    await sync_sources(session, settings)
    configured = {s.id: s for s in settings.sources}
    stats = await source_stats(session)
    result = []
    # Manual vacancies first (the user's own), then the YAML order, then sources removed from YAML.
    order = {MANUAL_SOURCE_ID: -1, **{sid: i for i, sid in enumerate(configured)}}
    for source in sorted(stats.sources, key=lambda s: order.get(s.id, 10**6)):
        if source.id == MANUAL_SOURCE_ID and source.id not in stats.with_vacancies:
            continue  # shown once something was created by hand (spec §5.5)
        cfg = configured.get(source.id)
        last = stats.last_runs.get(source.id)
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
                total=stats.totals.get(source.id, 0),
                new_count=stats.new_counts.get(source.id, 0),
                last_run=RunOut.model_validate(last) if last else None,
                running=source.id in stats.running,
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
    run = await get_run_of(session, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    session: SessionDep,
    source_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[Run]:
    return await recent_runs(session, source_id, limit)


class RunFailureOut(BaseModel):
    url: str | None
    files: list[str]


@router.get("/runs/{run_id}/failure")
async def run_failure(session: SessionDep, run_id: int) -> RunFailureOut:
    run = await get_run(session, run_id)
    files = files_for(get_env().data_dir, run.source_id, run_id)
    url = None
    if meta := files.get("meta.json"):
        try:
            value = json.loads(meta.read_text(encoding="utf-8"))
            if isinstance(value, dict) and isinstance(value.get("url"), str):
                url = value["url"]
        except (ValueError, OSError):
            pass  # A partial or expired snapshot must not hide other files.
    return RunFailureOut(url=url, files=list(files))


@router.get("/runs/{run_id}/failure/{name}")
async def failure_file(session: SessionDep, run_id: int, name: str) -> FileResponse:
    run = await get_run(session, run_id)
    path = files_for(get_env().data_dir, run.source_id, run_id).get(name)
    if path is None:
        raise HTTPException(404, "file not found")
    screenshot = name == "screenshot.png"
    return FileResponse(
        path,
        filename=name,
        media_type="image/png" if screenshot else "application/octet-stream",
        content_disposition_type="inline" if screenshot else "attachment",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
