"""The analyst (spec 025 §7.3): questions, the stream of a run, the journal."""

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from vacancy_aggregator.analyst import runs, service
from vacancy_aggregator.api.deps import (
    LlmStoreDep,
    SecretStoreDep,
    SessionDep,
    SessionFactory,
    SessionFactoryDep,
    SettingsDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.schemas import (
    AnalystAsk,
    AnalystCommandRef,
    AnalystRunOut,
    AnalystRunPatch,
    AnalystRunsPage,
    AnalystRunSummary,
    AnalystStatus,
)
from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.db.models import AnalystRun
from vacancy_aggregator.domain.skill_match import match_floor
from vacancy_aggregator.skills.registry import Registry

router = APIRouter(tags=["analyst"])


@router.get("/analyst", response_model=AnalystStatus)
async def status(
    store: LlmStoreDep, secrets: SecretStoreDep, settings: SettingsDep
) -> AnalystStatus:
    config = store.load()
    reason = None
    try:
        service.prepare(config, secrets, get_env(), settings.analyst, None)
    except service.AnalystUnavailable as exc:
        reason = str(exc)
    default_command = config.default_command("analyst")
    return AnalystStatus(
        available=reason is None,
        reason=reason,
        commands=[
            AnalystCommandRef(id=c.id, title=c.title)
            for c in config.commands_of_kind("analyst")
            if c.enabled
        ],
        default_command=default_command.id if default_command is not None else None,
    )


def _line(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode()


async def _ndjson(
    factory: SessionFactory,
    prepared: service.Prepared,
    question: str,
    registry: Registry,
) -> AsyncIterator[bytes]:
    async for event in service.run_stream(factory, prepared, question, registry):
        yield _line(event)


@router.post("/analyst/runs")
async def ask(
    body: AnalystAsk,
    store: LlmStoreDep,
    secrets: SecretStoreDep,
    settings: SettingsDep,
    skill_store: SkillStoreDep,
    factory: SessionFactoryDep,
) -> StreamingResponse:
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "пустой вопрос")
    try:
        prepared = service.prepare(
            store.load(),
            secrets,
            get_env(),
            settings.analyst,
            body.command_id,
            match_floor(settings),
        )
    except service.AnalystUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    return StreamingResponse(
        _ndjson(factory, prepared, question, skill_store.load()),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/analyst/runs/{run_id}/stop")
async def stop(run_id: int) -> dict[str, bool]:
    return {"stopped": service.stop(run_id)}


def _summary(row: AnalystRun) -> dict[str, Any]:
    fields = AnalystRunSummary.model_fields.keys() - {"status"}
    return {**{f: getattr(row, f) for f in fields}, "status": runs.shown_status(row)}


@router.get("/analyst/runs", response_model=AnalystRunsPage)
async def history(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
    before: int | None = None,
) -> AnalystRunsPage:
    rows = await runs.history(session, limit=limit + 1, before=before)
    page = rows[:limit]
    return AnalystRunsPage(
        items=[AnalystRunSummary(**_summary(r)) for r in page],
        next_before=page[-1].id if len(rows) > limit else None,
    )


def _out(row: AnalystRun) -> AnalystRunOut:
    fields = AnalystRunOut.model_fields.keys() - {"status"}
    return AnalystRunOut(**{f: getattr(row, f) for f in fields}, status=runs.shown_status(row))


@router.get("/analyst/runs/{run_id}", response_model=AnalystRunOut)
async def get_run(session: SessionDep, run_id: int) -> AnalystRunOut:
    try:
        return _out(await runs.get(session, run_id))
    except runs.RunNotFound as exc:
        raise HTTPException(404, "запуск не найден") from exc


@router.patch("/analyst/runs/{run_id}", response_model=AnalystRunOut)
async def mark_run(session: SessionDep, run_id: int, body: AnalystRunPatch) -> AnalystRunOut:
    try:
        return _out(await runs.mark(session, run_id, wrong=body.wrong, comment=body.comment))
    except runs.RunNotFound as exc:
        raise HTTPException(404, "запуск не найден") from exc
