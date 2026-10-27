"""Manual run queue in the `runs` table (plan §6): the API enqueues, the worker executes."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Run

CHANNEL = "runs"


@dataclass(frozen=True)
class Enqueued:
    batch_id: uuid.UUID
    queued: list[str]  # source ids with a new queued run
    busy: list[str]  # already queued or running: ignored (spec §6)


async def enqueue_runs(
    session: AsyncSession, source_ids: list[str], *, trigger: str = "manual"
) -> Enqueued:
    active = set(
        await session.scalars(
            select(Run.source_id).where(
                Run.source_id.in_(source_ids),
                Run.status.in_(("queued", "running")),
                Run.vacancy_id.is_(None),  # a one-vacancy refresh does not block the source
            )
        )
    )
    batch_id = uuid.uuid4()
    queued = [sid for sid in source_ids if sid not in active]
    for source_id in queued:
        session.add(Run(source_id=source_id, batch_id=batch_id, trigger=trigger, status="queued"))
    await session.flush()
    if queued:
        await session.execute(text(f"NOTIFY {CHANNEL}"))  # delivered on commit
    return Enqueued(batch_id=batch_id, queued=queued, busy=[s for s in source_ids if s in active])


async def queued_batches(session: AsyncSession) -> dict[uuid.UUID, dict[str, int]]:
    """batch_id -> {source_id: run_id} for queued source runs, oldest first."""
    rows = await session.execute(
        select(Run.batch_id, Run.source_id, Run.id)
        .where(Run.status == "queued", Run.vacancy_id.is_(None))
        .order_by(Run.requested_at)
    )
    batches: dict[uuid.UUID, dict[str, int]] = {}
    for batch_id, source_id, run_id in rows:
        batches.setdefault(batch_id, {})[source_id] = run_id
    return batches


async def queued_refreshes(session: AsyncSession) -> list[int]:
    """Queued one-vacancy refresh runs (spec §8.3), oldest first."""
    return list(
        await session.scalars(
            select(Run.id)
            .where(Run.status == "queued", Run.vacancy_id.is_not(None))
            .order_by(Run.requested_at)
        )
    )


async def fail_interrupted_runs(session: AsyncSession) -> int:
    """Mark `running` runs whose process died as failed.

    A live run holds the advisory lock of its source (runs.pipeline), so a run is interrupted
    exactly when that lock is free. This keeps a concurrent `va fetch` from the CLI intact.
    """
    # Refreshes run only in the worker: at its start a running one is dead.
    result = await session.execute(
        update(Run)
        .where(Run.status == "running", Run.vacancy_id.is_not(None))
        .values(status="failed", finished_at=datetime.now(UTC), error="прервано: перезапуск")
    )
    failed = result.rowcount or 0
    source_ids = set(
        await session.scalars(
            select(Run.source_id).where(Run.status == "running", Run.vacancy_id.is_(None))
        )
    )
    for source_id in source_ids:
        key = func.hashtext(f"run:{source_id}")
        if not await session.scalar(select(func.pg_try_advisory_lock(key))):
            continue  # really running
        try:
            result = await session.execute(
                update(Run)
                .where(
                    Run.source_id == source_id, Run.status == "running", Run.vacancy_id.is_(None)
                )
                .values(
                    status="failed",
                    finished_at=datetime.now(UTC),
                    error="прервано: процесс сборщика был перезапущен",
                )
            )
            failed += result.rowcount or 0
        finally:
            await session.scalar(select(func.pg_advisory_unlock(key)))
    return failed
