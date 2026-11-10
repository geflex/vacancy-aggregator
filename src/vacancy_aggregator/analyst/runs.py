"""The journal of analyst runs (spec 025 §8)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import AnalystRun

# A run still `running` after this was cut off by a restart: shown as stopped.
STALE_AFTER = timedelta(minutes=10)


class RunNotFound(LookupError):
    pass


def shown_status(run: AnalystRun, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if run.status == "running" and now - run.created_at > STALE_AFTER:
        return "stopped"
    return run.status


async def start(session: AsyncSession, **fields: Any) -> AnalystRun:
    row = AnalystRun(status="running", **fields)
    session.add(row)
    await session.flush()
    return row


async def finish(session: AsyncSession, run_id: int, **fields: Any) -> None:
    await session.execute(update(AnalystRun).where(AnalystRun.id == run_id).values(**fields))


async def get(session: AsyncSession, run_id: int) -> AnalystRun:
    row = await session.get(AnalystRun, run_id)
    if row is None:
        raise RunNotFound(run_id)
    return row


async def history(session: AsyncSession, *, limit: int, before: int | None) -> list[AnalystRun]:
    """Newest first; `before` — the id to continue after."""
    stmt = select(AnalystRun).order_by(AnalystRun.id.desc()).limit(limit)
    if before is not None:
        stmt = stmt.where(AnalystRun.id < before)
    return list(await session.scalars(stmt))


async def mark(session: AsyncSession, run_id: int, *, wrong: bool, comment: str) -> AnalystRun:
    row = await get(session, run_id)
    row.wrong, row.wrong_comment = wrong, comment if wrong else ""
    await session.flush()
    return row
