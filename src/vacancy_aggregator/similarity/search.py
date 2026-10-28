"""Similar vacancies (spec §7, plan §5.3; stored pairs — spec 004 §2).

Candidates come from MinHash LSH bands (`vacancy_lsh`), the score is pg_trgm `similarity()` of
`similarity_text`, so the threshold in settings keeps its meaning. A plain `%` scan with the
trigram index took ~50 s on 100k long descriptions; this keeps it to the candidate set.

The live lookup (~0.25 s) runs once per vacancy text: its result is stored in
`vacancy_similarity` in both directions and read from there.
"""

from dataclasses import dataclass

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.db.models import Vacancy, VacancyLsh, VacancySimilarity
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


async def _live(
    session: AsyncSession, target: Vacancy, *, threshold: float, limit: int, own_group: bool
) -> list[Similar]:
    vacancy_id = target.id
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
    if target.group_id is not None and not own_group:
        stmt = stmt.where(Vacancy.group_id.is_distinct_from(target.group_id))
    rows = await session.execute(stmt)
    return [Similar(row.id, round(float(row.score), 4)) for row in rows]


def is_stale(vacancy: Vacancy, dedup: DedupSettings) -> bool:
    """Its stored pairs do not cover the current settings."""
    return (
        vacancy.similar_threshold is None
        or vacancy.similar_limit is None
        or vacancy.similar_threshold > dedup.similarity_threshold + 1e-6
        or vacancy.similar_limit < dedup.max_candidates
    )


def stale_condition(dedup: DedupSettings):
    return or_(
        Vacancy.similar_threshold.is_(None),
        Vacancy.similar_limit.is_(None),
        Vacancy.similar_threshold > dedup.similarity_threshold + 1e-6,
        Vacancy.similar_limit < dedup.max_candidates,
    )


async def store_similar(session: AsyncSession, vacancy_id: int, dedup: DedupSettings) -> None:
    """Recompute and store the vacancy's pairs (after its text changed or the settings did)."""
    # Fresh generated columns: the text may have just changed in this session.
    target = await session.get(Vacancy, vacancy_id, populate_existing=True)
    if target is None:
        return
    found = await _live(
        session,
        target,
        threshold=dedup.similarity_threshold,
        limit=dedup.max_candidates,
        own_group=True,
    )
    pair = VacancySimilarity
    await session.execute(
        delete(pair).where(or_(pair.vacancy_id == vacancy_id, pair.other_id == vacancy_id))
    )
    rows = [
        row
        for s in found
        for row in (
            {"vacancy_id": vacancy_id, "other_id": s.vacancy_id, "score": s.similarity},
            {"vacancy_id": s.vacancy_id, "other_id": vacancy_id, "score": s.similarity},
        )
    ]
    if rows:
        await session.execute(insert(VacancySimilarity), rows)
    await session.execute(
        update(Vacancy)
        .where(Vacancy.id == vacancy_id)
        .values(similar_threshold=dedup.similarity_threshold, similar_limit=dedup.max_candidates)
    )


async def forget_similar(session: AsyncSession, vacancy_id: int) -> None:
    """The text changed: the stored pairs are wrong until recomputed."""
    await session.execute(
        update(Vacancy)
        .where(Vacancy.id == vacancy_id)
        .values(similar_threshold=None, similar_limit=None)
    )


async def find_similar(
    session: AsyncSession,
    vacancy_id: int,
    *,
    threshold: float,
    limit: int,
    dedup: DedupSettings | None = None,
) -> list[Similar]:
    """Whole database, any source; excludes the vacancy itself and its group members.

    Read from the stored pairs when they cover the request, otherwise computed live.
    """
    target = await session.get(Vacancy, vacancy_id)
    if target is None:
        return []
    covered = (
        dedup is not None
        and not is_stale(target, dedup)
        and threshold >= (target.similar_threshold or 0) - 1e-6
        and limit <= (target.similar_limit or 0)
    )
    if not covered:
        return await _live(session, target, threshold=threshold, limit=limit, own_group=False)
    stmt = (
        select(VacancySimilarity.other_id, VacancySimilarity.score)
        .join(Vacancy, Vacancy.id == VacancySimilarity.other_id)
        .where(VacancySimilarity.vacancy_id == vacancy_id, VacancySimilarity.score >= threshold)
        .order_by(VacancySimilarity.score.desc(), VacancySimilarity.other_id)
        .limit(limit)
    )
    if target.group_id is not None:
        stmt = stmt.where(Vacancy.group_id.is_distinct_from(target.group_id))
    rows = await session.execute(stmt)
    return [Similar(row.other_id, round(float(row.score), 4)) for row in rows]
