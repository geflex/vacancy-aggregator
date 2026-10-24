"""Similar vacancies by trigram similarity of title + description (spec §7, plan §5.3)."""

from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy


@dataclass(frozen=True)
class Similar:
    vacancy_id: int
    similarity: float


async def find_similar(
    session: AsyncSession, vacancy_id: int, *, threshold: float, limit: int
) -> list[Similar]:
    """Whole database, any source; excludes the vacancy itself and its group members."""
    target = await session.get(Vacancy, vacancy_id)
    if target is None:
        return []
    # `%` uses this threshold and the GIN trigram index; SET LOCAL lasts until the transaction ends.
    await session.execute(
        text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"), {"t": str(threshold)}
    )
    score = func.similarity(Vacancy.similarity_text, target.similarity_text)
    stmt = (
        select(Vacancy.id, score.label("score"))
        .where(Vacancy.similarity_text.op("%")(target.similarity_text), Vacancy.id != vacancy_id)
        .order_by(score.desc(), Vacancy.id)
        .limit(limit)
    )
    if target.group_id is not None:
        stmt = stmt.where(Vacancy.group_id.is_distinct_from(target.group_id))
    rows = await session.execute(stmt)
    return [Similar(row.id, round(float(row.score), 4)) for row in rows]
