"""The background orchestrator of a feed review run (spec 052 §6)."""

import asyncio
import contextlib
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import FeedReviewAction, FeedReviewItem, Vacancy
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.feed_review import actions, material, service, store
from vacancy_aggregator.feed_review.schemas import FeedDecisionReply, FeedTriageReply
from vacancy_aggregator.feed_review.service import PreparedCommand, TokenUsage
from vacancy_aggregator.llm.config import ChatLimits, FeedReviewSettings
from vacancy_aggregator.llm.prompt import resume_text

SessionFactory = async_sessionmaker[AsyncSession]
_running: dict[int, asyncio.Task[None]] = {}
TRIAGE_CHUNK = 25
DECISION_CONCURRENCY = 3


def is_running(run_id: int) -> bool:
    return run_id in _running and not _running[run_id].done()


def start(
    run_id: int,
    factory: SessionFactory,
    prepared: PreparedCommand,
    *,
    limits: ChatLimits,
    deps: actions.Deps,
    settings: FeedReviewSettings,
) -> None:
    if is_running(run_id):
        return
    task = asyncio.create_task(
        _run(factory, run_id, prepared, limits, deps, settings), name=f"feed-review-{run_id}"
    )
    _running[run_id] = task
    task.add_done_callback(lambda _: _running.pop(run_id, None))


async def stop(run_id: int) -> None:
    task = _running.get(run_id)
    if task is None or task.done():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task


async def _resumes(session: AsyncSession, registry: Any) -> tuple[str, str]:
    try:
        row = await cv_domain.get_profile(session)
        profile = cv_domain.parse_profile(row.document)
        resolution = resolve(profile, {}, registry, date.today(), show_projects=True)
        full = resume_text(resolution.cv)
    except Exception:
        return "", ""
    return full, full[:2000]


async def _run(
    factory: SessionFactory,
    run_id: int,
    prepared: PreparedCommand,
    limits: ChatLimits,
    deps: actions.Deps,
    settings: FeedReviewSettings,
) -> None:
    try:
        async with factory.begin() as session:
            run = await store.get_run(session, run_id)
            await store.status(session, run, "running")
            resume, profile = await _resumes(session, deps.registry)
            new = await store.items_in_states(session, run_id, ("new",))
            chunked = [new[i : i + TRIAGE_CHUNK] for i in range(0, len(new), TRIAGE_CHUNK)]
        for chunk in chunked:
            await _triage_chunk(factory, run_id, prepared, chunk, profile, settings, deps)
        async with factory() as session:
            run = await store.get_run(session, run_id)
            pending = await store.items_in_states(session, run_id, ("triaged",))
        semaphore = asyncio.Semaphore(DECISION_CONCURRENCY)

        async def decision(item_id: int) -> None:
            async with semaphore:
                await _decide_item(
                    factory,
                    run_id,
                    item_id,
                    prepared,
                    limits,
                    resume,
                    profile,
                    settings,
                    deps,
                )

        await asyncio.gather(*(decision(item.id) for item in pending))
        async with factory.begin() as session:
            run = await store.get_run(session, run_id)
            counts = await store.refresh_counts(session, run)
            waiting = await session.scalar(
                select(FeedReviewItem.id)
                .where(FeedReviewItem.run_id == run_id, FeedReviewItem.state == "waiting")
                .limit(1)
            )
            if counts.get("pending") or waiting:
                await store.status(session, run, "awaiting_user")
            else:
                await store.status(session, run, "done")
    except asyncio.CancelledError:
        async with factory.begin() as session:
            run = await store.get_run(session, run_id)
            await store.refresh_counts(session, run)
            await store.status(session, run, "stopped")
        raise
    except Exception as exc:
        async with factory.begin() as session:
            run = await store.get_run(session, run_id)
            await store.status(session, run, "failed", error=str(exc) or exc.__class__.__name__)


async def _triage_chunk(
    factory: SessionFactory,
    run_id: int,
    prepared: PreparedCommand,
    chunk: list[FeedReviewItem],
    profile: str,
    settings: FeedReviewSettings,
    deps: actions.Deps,
) -> None:
    cards = [item.snapshot or {} for item in chunk]
    async with factory.begin() as session:
        run = await store.get_run(session, run_id)
        user = material.build_triage_user_prompt(run.filters or {}, profile, cards)
    try:
        result = await service.triage(prepared, user)
    except service.FeedReviewError as exc:
        async with factory.begin() as session:
            for source in chunk:
                item = await store.get_item(session, run_id, source.id)
                item.state, item.error = "error", str(exc)
            run = await store.get_run(session, run_id)
            await store.refresh_counts(session, run)
        return
    reply: FeedTriageReply = result.reply
    usage = result.usage
    by_id = {row.position_id: row for row in reply.items}
    async with factory.begin() as session:
        run = await store.get_run(session, run_id)
        run.input_tokens = int(run.input_tokens or 0) + usage.input_tokens
        run.output_tokens = int(run.output_tokens or 0) + usage.output_tokens
        if usage.cached_input_tokens is not None:
            run.cached_input_tokens = int(run.cached_input_tokens or 0) + usage.cached_input_tokens
        for source in chunk:
            item = await store.get_item(session, run_id, source.id)
            item.input_tokens = int(item.input_tokens or 0) + usage.input_tokens
            item.output_tokens = int(item.output_tokens or 0) + usage.output_tokens
            item.cached_input_tokens = usage.cached_input_tokens
            row = by_id.get(item.position_id)
            if row is None:
                item.state, item.error = "error", "модель пропустила позицию"
                continue
            item.triage = row.model_dump()
            item.error = None
            created: list[FeedReviewAction] = []
            note = (row.note or "").strip()
            if row.verdict == "keep":
                item.state = "triaged"
            elif row.verdict == "hide":
                item.state = "decided"
                created.append(
                    await actions.propose(
                        session,
                        item,
                        "hide",
                        {"hide_reasons": [row.reason] if row.reason else ["other"]},
                    )
                )
            else:
                item.state = "decided"
                created.append(await actions.propose(session, item, "delete", {"exclude": True}))
            if item.state == "decided" and note:
                created.append(await actions.propose(session, item, "note", {"note": note}))
            for action in created:
                confirmed = {
                    "hide": settings.confirm.hide,
                    "delete": settings.confirm.delete,
                    "note": settings.confirm.notes,
                }.get(action.kind, True)
                if not confirmed:
                    action.auto = True
                    await actions.apply_one(session, action, deps)
                    await session.flush()
        await store.refresh_counts(session, run)


async def _decide_item(
    factory: SessionFactory,
    run_id: int,
    item_id: int,
    prepared: PreparedCommand,
    limits: ChatLimits,
    resume: str,
    profile: str,
    settings: FeedReviewSettings,
    deps: actions.Deps,
) -> None:
    async with factory() as session:
        item = await store.get_item(session, run_id, item_id)
        run = await store.get_run(session, run_id)
        snapshot = item.snapshot or {}
        vacancy = (
            await session.get(Vacancy, item.target_vacancy_id) if item.target_vacancy_id else None
        )
        description = vacancy.effective_description if vacancy else ""
        user = material.build_decision_user_prompt(
            run.filters or {},
            resume,
            snapshot,
            description or "",
            resume_chars=limits.resume_chars,
            vacancy_chars=limits.vacancy_chars,
            tailor_allowed=snapshot.get("target", {}).get("platform")
            not in set(settings.no_tailor_platforms),
        )
        item.state, item.system_prompt = "deciding", prepared.prompts["decide"]
        item.context = {"target": snapshot.get("target"), "scheme": "FeedDecisionReply"}
        await session.flush()
    try:
        result = await service.decide(prepared, user)
    except service.FeedReviewError as exc:
        async with factory.begin() as session:
            item = await store.get_item(session, run_id, item_id)
            item.state, item.error = "error", str(exc)
            run = await store.get_run(session, run_id)
            await store.refresh_counts(session, run)
        return
    reply: FeedDecisionReply = result.reply
    usage: TokenUsage = result.usage
    async with factory.begin() as session:
        item = await store.get_item(session, run_id, item_id)
        run = await store.get_run(session, run_id)
        run.input_tokens = int(run.input_tokens or 0) + usage.input_tokens
        run.output_tokens = int(run.output_tokens or 0) + usage.output_tokens
        if usage.cached_input_tokens is not None:
            run.cached_input_tokens = int(run.cached_input_tokens or 0) + usage.cached_input_tokens
        item.input_tokens = int(item.input_tokens or 0) + usage.input_tokens
        item.output_tokens = int(item.output_tokens or 0) + usage.output_tokens
        item.cached_input_tokens = usage.cached_input_tokens
        item.decision = reply.model_dump()
        item.error = None
        item.state = "decided"
        created: list[FeedReviewAction] = []
        note = (reply.note or "").strip()
        if reply.verdict == "hide":
            created.append(
                await actions.propose(
                    session,
                    item,
                    "hide",
                    {"hide_reasons": reply.hide_reasons},
                )
            )
        elif reply.verdict == "priority":
            created.append(
                await actions.propose(
                    session,
                    item,
                    "priority",
                    {"priority": reply.priority},
                )
            )
        if note:
            created.append(await actions.propose(session, item, "note", {"note": note}))
        await session.flush()
        for action in created:
            confirmed = {
                "hide": settings.confirm.hide,
                "priority": settings.confirm.priority,
                "note": settings.confirm.notes,
                "delete": settings.confirm.delete,
                "metadata": settings.confirm.metadata,
            }.get(action.kind, True)
            if not confirmed:
                action.auto = True
                await actions.apply_one(session, action, deps)
                await session.flush()
        await actions.maybe_mark(session, item)
        await store.refresh_counts(session, run)
