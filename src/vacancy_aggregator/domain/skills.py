"""The skills registry against the stored vacancies (spec 007 §3.3, §4, §5)."""

from sqlalchemy import case, column, func, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.vacancies import skills_stale


async def vacancy_counts(session: AsyncSession, version: str) -> tuple[int, int]:
    """`(total, stale)`: all vacancies and those extracted with another `extraction_version`
    (the registries' pages show how many are left to re-extract)."""
    total = await session.scalar(select(func.count()).select_from(Vacancy)) or 0
    stale = await session.scalar(
        select(func.count()).select_from(Vacancy).where(skills_stale(version))
    )
    return total, stale or 0


async def skill_counts(session: AsyncSession) -> dict[str, int]:
    """Vacancies per skill name (`key`-like: lowercased, trimmed) of `effective_metadata`."""
    skills = Vacancy.effective_metadata["skills"]
    element = func.jsonb_array_elements(
        case((func.jsonb_typeof(skills) == "array", skills), else_=literal_column("'[]'::jsonb"))
    ).table_valued(column("value", JSONB))
    name = func.lower(func.btrim(element.c.value["name"].astext))
    rows = await session.execute(
        select(name, func.count(func.distinct(Vacancy.id)))
        .select_from(Vacancy)
        .join(element, literal_column("true"))
        .group_by(name)
    )
    return {name: count for name, count in rows.all()}


async def platform_skill_lists(session: AsyncSession) -> list[list[str]]:
    """The platforms' own skill names of every vacancy that has them."""
    rows = await session.scalars(
        select(Vacancy.platform_skills).where(Vacancy.platform_skills.is_not(None))
    )
    return [r for r in rows if isinstance(r, list)]
