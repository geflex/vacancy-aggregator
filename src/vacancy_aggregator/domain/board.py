"""The applications board (spec 002 §4.3): vacancies with an application and candidates."""

from datetime import datetime
from typing import Any

from sqlalchemy import Row, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies.registry import norms_of_companies, vacancy_norm
from vacancy_aggregator.db.models import (
    Application,
    ApplicationEvent,
    Company,
    CompanyName,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain.feed import group_application, is_group_representative

CANDIDATES_LIMIT = 500


def _board_filters(stmt: Any, source_id: str | None, priority: list[int], q: str | None) -> Any:
    if source_id:
        stmt = stmt.where(Vacancy.source_id == source_id)
    if priority:
        stmt = stmt.where(VacancyGroup.priority.in_(priority))
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(
                Vacancy.effective_title.ilike(pattern),
                Vacancy.effective_metadata["company"].astext.ilike(pattern),
                # by the company's canonical name or any spelling (spec 021 §4.1)
                vacancy_norm().in_(
                    norms_of_companies(
                        union(
                            select(CompanyName.company_id).where(CompanyName.name.ilike(pattern)),
                            select(Company.id).where(Company.name.ilike(pattern)),
                        )
                    )
                ),
            )
        )
    return stmt


async def applied(
    session: AsyncSession, source_id: str | None, priority: list[int], q: str | None
) -> list[Row[tuple[Vacancy, datetime, datetime | None]]]:
    """Vacancies with an application: by priority, then by the latest event."""
    last_event = (
        select(func.max(ApplicationEvent.created_at))
        .where(ApplicationEvent.application_id == Application.id)
        .scalar_subquery()
    )
    stmt = (
        select(Vacancy, Application.applied_at, last_event.label("last_event_at"))
        .join(Application, Application.vacancy_id == Vacancy.id)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .order_by(func.coalesce(VacancyGroup.priority, 0).desc(), last_event.desc())
    )
    return list((await session.execute(_board_filters(stmt, source_id, priority, q))).all())


async def candidates(
    session: AsyncSession, source_id: str | None, priority: list[int], q: str | None
) -> list[Vacancy]:
    """Vacancies with a priority and no application yet, by priority, newest first within a
    level; a group once in the common list."""
    stmt = (
        select(Vacancy)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(VacancyGroup.priority.is_not(None), ~group_application().exists())
        .where(VacancyGroup.hidden.is_(False))
        .order_by(
            VacancyGroup.priority.desc(),
            func.coalesce(Vacancy.published_at, Vacancy.first_seen_at).desc(),
            Vacancy.id.desc(),
        )
        .limit(CANDIDATES_LIMIT)
    )
    if not source_id:  # a group once, like in the common feed (spec 002 §4.3)
        stmt = stmt.where(is_group_representative())
    return list(await session.scalars(_board_filters(stmt, source_id, priority, q)))
