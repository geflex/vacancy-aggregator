"""Interrupted runs, their recovery and the worker's upkeep (spec 040 §5, §6.3)."""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vacancy_aggregator.config import Settings
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.runs.locks import source_key, try_lock, unlock, vacancy_key
from vacancy_aggregator.runs.queue import CHANNEL

log = logging.getLogger(__name__)

INTERRUPTED_SOURCE = "прервано: процесс сборщика был перезапущен"
INTERRUPTED_ONE = "прервано: перезапуск"
INTERRUPTED_STOP = "прервано: остановка воркера"

# How often the worker looks for interrupted runs and undelivered messages (spec 040 §6.3).
SWEEP_INTERVAL_S = 300


async def mark_interrupted(session: AsyncSession, *, error: str = INTERRUPTED_SOURCE) -> list[int]:
    """Mark `running` runs whose process died (or whose shutdown grace ran out) as failed.

    A live run holds the advisory lock of its source (or of itself, for a one-vacancy run),
    so a free lock means the process is gone. A concurrent `va fetch` from the CLI keeps its
    run intact (spec 040 §5.1).
    """
    now = datetime.now(UTC)
    interrupted: list[int] = []

    one_vacancy = list(
        await session.scalars(select(Run.id).where(Run.status == "running", Run.one_vacancy()))
    )
    one_error = INTERRUPTED_STOP if error == INTERRUPTED_STOP else INTERRUPTED_ONE
    for run_id in one_vacancy:
        key = vacancy_key(run_id)
        if not await try_lock(session, key):
            continue  # really running
        try:
            result = await session.execute(
                update(Run)
                .where(Run.id == run_id, Run.status == "running")
                .values(status="failed", finished_at=now, interrupted_at=now, error=one_error)
                .returning(Run.id)
            )
            interrupted += list(result.scalars())
        finally:
            await unlock(session, key)

    source_ids = set(
        await session.scalars(
            select(Run.source_id).where(Run.status == "running", ~Run.one_vacancy())
        )
    )
    for source_id in source_ids:
        key = source_key(source_id)
        if not await try_lock(session, key):
            continue  # really running
        try:
            result = await session.execute(
                update(Run)
                .where(
                    Run.source_id == source_id,
                    Run.status == "running",
                    ~Run.one_vacancy(),
                )
                .values(status="failed", finished_at=now, interrupted_at=now, error=error)
                .returning(Run.id)
            )
            interrupted += list(result.scalars())
        finally:
            await unlock(session, key)
    return interrupted


async def enqueue_recoveries(session: AsyncSession, settings: Settings) -> uuid.UUID | None:
    """Queue one recovery batch for the sources whose latest run was interrupted (spec 040 §5.2).

    A recovery run carries `recovery_of_id`, so an interrupted run is recovered at most once;
    a recovery that is itself interrupted gets its own recovery. Sources with an active run
    are skipped: the next sweep will pick them up.
    """
    if not settings.collection.scheduled:
        return None
    enabled = {source.id for source in settings.sources if source.enabled}
    active = set(
        await session.scalars(select(Run.source_id).where(Run.status.in_(("queued", "running"))))
    )
    child = aliased(Run)
    latest_run = aliased(Run)
    latest = (
        select(Run.source_id, func.max(Run.id).label("id"))
        .where(~Run.one_vacancy())
        .group_by(Run.source_id)
        .subquery()
    )
    has_recovery = select(child.id).where(child.recovery_of_id == latest_run.id).exists()
    interrupted = list(
        await session.scalars(
            select(latest_run)
            .join(latest, latest_run.id == latest.c.id)
            .where(
                latest_run.interrupted_at.is_not(None),
                latest_run.vacancy_id.is_(None),
                latest_run.link.is_(None),
                ~has_recovery,
            )
            .order_by(latest_run.id)
        )
    )
    recovered = [
        latest_run
        for latest_run in interrupted
        if latest_run.source_id in enabled and latest_run.source_id not in active
    ]
    if not recovered:
        return None
    batch_id = uuid.uuid4()
    for interrupted_run in recovered:
        session.add(
            Run(
                source_id=interrupted_run.source_id,
                batch_id=batch_id,
                trigger="recovery",
                status="queued",
                recovery_of_id=interrupted_run.id,
            )
        )
    await session.flush()
    await session.execute(text(f"NOTIFY {CHANNEL}"))
    log.info(
        "recovery queued for %s",
        ", ".join(run.source_id for run in recovered),
    )
    return batch_id
