"""Applications that used a resume (spec 016 §5)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import (
    Application,
    CvFile,
    Vacancy,
)

# --- applications that used a resume (spec 016 §5) ----------------------------------------------

type UsedBy = tuple[Application, str, str | None]  # the application, vacancy title, company


async def _applications_where(session: AsyncSession, clause: Any) -> list[UsedBy]:
    company = Vacancy.effective_metadata["company"].astext
    rows = await session.execute(
        select(Application, Vacancy.effective_title, company)
        .join(Vacancy, Vacancy.id == Application.vacancy_id)
        .where(clause)
        .order_by(Application.applied_at.desc())
    )
    return [(a, title, comp) for a, title, comp in rows]


async def snapshot_applications(session: AsyncSession, snapshot_id: int) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_snapshot_id == snapshot_id)


async def snapshots_applications(session: AsyncSession, snapshot_ids: list[int]) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_snapshot_id.in_(snapshot_ids))


async def file_applications(session: AsyncSession, file_id: int) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_file_id == file_id)


async def all_files(session: AsyncSession) -> list[CvFile]:
    """Newest first (the application dialog, spec 016 §8)."""
    return list(
        await session.scalars(select(CvFile).order_by(CvFile.created_at.desc(), CvFile.id.desc()))
    )
