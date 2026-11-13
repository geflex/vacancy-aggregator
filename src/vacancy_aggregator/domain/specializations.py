"""The specializations registry against the stored vacancies (spec 013 §4.2, §5)."""

from typing import Any

from sqlalchemy import case, func, literal_column, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy


def _specializations() -> Any:
    """`effective_metadata.specialization` as rows of strings (an array; anything else — none)."""
    node = Vacancy.effective_metadata["specialization"]
    return func.jsonb_array_elements_text(
        case((func.jsonb_typeof(node) == "array", node), else_=literal_column("'[]'::jsonb"))
    ).table_valued("value")


async def specialization_counts(session: AsyncSession) -> dict[str, int]:
    """Vacancies per specialization name (lowercased, trimmed)."""
    element = _specializations()
    name = func.lower(func.btrim(element.c.value))
    rows = await session.execute(
        select(name, func.count(func.distinct(Vacancy.id)))
        .select_from(Vacancy)
        .join(element, literal_column("true"))
        .group_by(name)
    )
    return {name: count for name, count in rows.all()}


async def titles_without_specialization(session: AsyncSession) -> list[str]:
    """Titles of the vacancies no specialization was found for (spec 013 §4.2)."""
    has_any = select(literal_column("1")).select_from(_specializations()).exists()
    rows = await session.scalars(select(Vacancy.title).where(not_(has_any)))
    return [r for r in rows if r]
