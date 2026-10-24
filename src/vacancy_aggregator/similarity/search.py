"""Similar vacancies (spec §7, plan §5.3).

Candidates come from MinHash LSH bands (`vacancy_lsh`), the score is pg_trgm `similarity()` of
`similarity_text`, so the threshold in settings keeps its meaning. A plain `%` scan with the
trigram index took ~50 s on 100k long descriptions; this keeps it to the candidate set.
"""

from dataclasses import dataclass

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Vacancy, VacancyLsh
from vacancy_aggregator.similarity.minhash import band_rows

MAX_CANDIDATES = 500


@dataclass(frozen=True)
class Similar:
    vacancy_id: int
    similarity: float


async def index_vacancy(session: AsyncSession, vacancy_id: int) -> None:
    """(Re)compute LSH bands after title/description changed (collection or manual edit)."""
    text = await session.scalar(select(Vacancy.similarity_text).where(Vacancy.id == vacancy_id))
    await session.execute(delete(VacancyLsh).where(VacancyLsh.vacancy_id == vacancy_id))
    rows = band_rows(vacancy_id, text or "")
    if rows:
        await session.execute(insert(VacancyLsh), rows)


async def find_similar(
    session: AsyncSession, vacancy_id: int, *, threshold: float, limit: int
) -> list[Similar]:
    """Whole database, any source; excludes the vacancy itself and its group members."""
    target = await session.get(Vacancy, vacancy_id)
    if target is None:
        return []
    own = (
        select(VacancyLsh.band, VacancyLsh.hash)
        .where(VacancyLsh.vacancy_id == vacancy_id)
        .subquery()
    )
    candidates = (
        select(VacancyLsh.vacancy_id)
        .join(own, (own.c.band == VacancyLsh.band) & (own.c.hash == VacancyLsh.hash))
        .where(VacancyLsh.vacancy_id != vacancy_id)
        .group_by(VacancyLsh.vacancy_id)
        .order_by(func.count().desc())
        .limit(MAX_CANDIDATES)
        .subquery()
    )
    score = func.similarity(Vacancy.similarity_text, target.similarity_text)
    stmt = (
        select(Vacancy.id, score.label("score"))
        .join(candidates, candidates.c.vacancy_id == Vacancy.id)
        .where(score >= threshold)
        .order_by(score.desc(), Vacancy.id)
        .limit(limit)
    )
    if target.group_id is not None:
        stmt = stmt.where(Vacancy.group_id.is_distinct_from(target.group_id))
    rows = await session.execute(stmt)
    return [Similar(row.id, round(float(row.score), 4)) for row in rows]
