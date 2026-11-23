"""Which runs still need their notification (spec 040 §4)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vacancy_aggregator.db.models import Run
from vacancy_aggregator.db.session import rowcount

# Runs finished earlier are not resent: notification about week-old work is noise (spec 040 §4.3).
PENDING_WINDOW = timedelta(hours=24)


async def batch_runs(session: AsyncSession, batch_id: object) -> list[Run]:
    """Finished notify runs of the batch whose message has not been handled yet."""
    return list(
        await session.scalars(
            select(Run)
            .where(
                Run.batch_id == batch_id,
                Run.status.not_in(("queued", "running")),
                Run.notify.is_(True),
                Run.notified_at.is_(None),
            )
            .order_by(Run.id)
        )
    )


async def pending_batches(session: AsyncSession, limit: int = 50) -> list[list[Run]]:
    """Batches with undelivered messages, oldest first (spec 040 §4.3).

    A batch waits while any of its runs is still queued or running: its message covers all of them.
    """
    active = aliased(Run)
    rows = list(
        await session.scalars(
            select(Run)
            .where(
                Run.notified_at.is_(None),
                Run.notify.is_(True),
                Run.finished_at.is_not(None),
                Run.finished_at > func.now() - PENDING_WINDOW,
                ~select(active.id)
                .where(
                    active.batch_id == Run.batch_id,
                    active.status.in_(("queued", "running")),
                )
                .exists(),
            )
            .order_by(Run.finished_at, Run.id)
            .limit(limit)
        )
    )
    batches: dict[object, list[Run]] = {}
    for run in rows:
        batches.setdefault(run.batch_id, []).append(run)
    return list(batches.values())


async def mark_handled(
    session: AsyncSession, run_ids: list[int], at: datetime | None = None
) -> int:
    """The notification flow handled these runs (sent or deliberately skipped)."""
    if not run_ids:
        return 0
    result = await session.execute(
        update(Run)
        .where(Run.id.in_(run_ids), Run.notified_at.is_(None))
        .values(notified_at=at or datetime.now(UTC))
    )
    return rowcount(result)


async def mark_stale(session: AsyncSession) -> int:
    """Runs older than the window are handled without sending (spec 040 §4.3)."""
    result = await session.execute(
        update(Run)
        .where(
            Run.notified_at.is_(None),
            Run.notify.is_(True),
            Run.finished_at.is_not(None),
            Run.finished_at <= func.now() - PENDING_WINDOW,
        )
        .values(notified_at=func.now())
    )
    return rowcount(result)
