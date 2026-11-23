"""Manual run queue in the `runs` table (plan §6): the API enqueues, the worker executes."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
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
                ~Run.one_vacancy(),  # a one-vacancy run does not block the source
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


@dataclass(frozen=True)
class QueuedBatch:
    trigger: str
    runs: dict[str, int]  # source_id -> run_id


async def queued_batches(session: AsyncSession) -> dict[uuid.UUID, QueuedBatch]:
    """batch_id -> its runs for queued source runs, oldest first."""
    rows = await session.execute(
        select(Run.batch_id, Run.source_id, Run.id, Run.trigger)
        .where(Run.status == "queued", ~Run.one_vacancy())
        .order_by(Run.requested_at)
    )
    batches: dict[uuid.UUID, QueuedBatch] = {}
    for batch_id, source_id, run_id, trigger in rows:
        batch = batches.setdefault(batch_id, QueuedBatch(trigger=trigger, runs={}))
        batch.runs[source_id] = run_id
    return batches


async def queued_refreshes(session: AsyncSession) -> list[int]:
    """Queued one-vacancy runs (refresh, spec §8.3; by a link, spec 023), oldest first."""
    return list(
        await session.scalars(
            select(Run.id)
            .where(Run.status == "queued", Run.one_vacancy())
            .order_by(Run.requested_at)
        )
    )
