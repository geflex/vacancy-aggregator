"""Manual deletion and the exclusion list (spec §5.4)."""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import Exclusion, Vacancy
from vacancy_aggregator.domain.groups import repair_groups


async def delete_vacancies(
    session: AsyncSession, ids: Sequence[int], *, exclude: bool = True
) -> int:
    """Delete vacancies for good, leaving exclusion records so collectors skip them.

    Manual vacancies (spec §5.5) are never collected, so they leave no exclusion record; with
    `exclude=False` no vacancy does ("не исключать", spec §5.4).
    """
    if not ids:
        return 0
    rows = (
        await session.execute(
            select(
                Vacancy.id,
                Vacancy.source_id,
                Vacancy.external_id,
                Vacancy.effective_title.label("title"),
                Vacancy.effective_metadata["company"].astext.label("company"),
                Vacancy.url,
                Vacancy.group_id,
            ).where(Vacancy.id.in_(ids))
        )
    ).all()
    if not rows:
        return 0
    keys = ("source_id", "external_id", "title", "company", "url")
    excluded = [
        {k: r._mapping[k] for k in keys}
        for r in rows
        if exclude and r.source_id != MANUAL_SOURCE_ID
    ]
    if excluded:
        await session.execute(
            insert(Exclusion)
            .values(excluded)
            .on_conflict_do_nothing(index_elements=[Exclusion.source_id, Exclusion.external_id])
        )
    groups = {r.group_id for r in rows if r.group_id is not None}
    await session.execute(delete(Vacancy).where(Vacancy.id.in_([r.id for r in rows])))
    await session.flush()
    await repair_groups(session, groups)
    return len(rows)


async def remove_exclusions(session: AsyncSession, ids: Sequence[int]) -> int:
    """The vacancy may be collected again on the next run if it is still on the platform."""
    if not ids:
        return 0
    result = await session.execute(delete(Exclusion).where(Exclusion.id.in_(ids)))
    return result.rowcount or 0
