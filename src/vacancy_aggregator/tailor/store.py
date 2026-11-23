"""The CV adaptation rows (spec 037 §6): one generation with its input, suggestions and tokens."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import CvAdaptation
from vacancy_aggregator.db.session import rowcount

STALE_ERROR = "генерация прервана"


class AdaptationNotFound(LookupError):
    pass


async def start(session: AsyncSession, **fields: Any) -> CvAdaptation:
    row = CvAdaptation(status="running", **fields)
    session.add(row)
    await session.flush()
    return row


async def finish(session: AsyncSession, adaptation_id: int, **fields: Any) -> None:
    row = await get(session, adaptation_id)
    for field, value in fields.items():
        setattr(row, field, value)
    await session.flush()


async def get(session: AsyncSession, adaptation_id: int) -> CvAdaptation:
    row = await session.get(CvAdaptation, adaptation_id)
    if row is None:
        raise AdaptationNotFound(adaptation_id)
    return row


async def list_(session: AsyncSession, variant_id: int, limit: int) -> list[CvAdaptation]:
    stmt = (
        select(CvAdaptation)
        .where(CvAdaptation.variant_id == variant_id)
        .order_by(CvAdaptation.created_at.desc(), CvAdaptation.id.desc())
        .limit(limit)
    )
    return list(await session.scalars(stmt))


async def supersede(session: AsyncSession, variant_id: int, exclude: int | None = None) -> int:
    """The variant's waiting adaptations: a new generation makes them outdated (spec 037 §5.1)."""
    where = [CvAdaptation.variant_id == variant_id, CvAdaptation.status == "pending"]
    if exclude is not None:
        where.append(CvAdaptation.id != exclude)
    result = await session.execute(update(CvAdaptation).where(*where).values(status="superseded"))
    return rowcount(result)


async def stop_stale(session: AsyncSession) -> int:
    """`running` rows left by a process that died mid-generation (spec 037 §6)."""
    result = await session.execute(
        update(CvAdaptation)
        .where(CvAdaptation.status == "running")
        .values(status="error", error=STALE_ERROR)
    )
    return rowcount(result)
