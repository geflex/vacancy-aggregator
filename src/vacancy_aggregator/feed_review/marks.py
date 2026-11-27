"""Review marks: a position is skipped while its fingerprint stays the same (spec 052 §4.4)."""

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import FeedReviewMark, Vacancy, VacancyRevision


def _digest(members: list[tuple[int, int]]) -> str:
    data = {
        "members": [{"id": vacancy_id, "revision": revision} for vacancy_id, revision in members],
        "size": len(members),
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


async def members_fingerprint(session: AsyncSession, position_id: int) -> str:
    """`sha256` of the group's membership and the last revision of every vacancy (spec §4.4)."""
    rows = (
        await session.execute(
            select(Vacancy.id, func.coalesce(func.max(VacancyRevision.id), 0))
            .outerjoin(VacancyRevision, VacancyRevision.vacancy_id == Vacancy.id)
            .where(Vacancy.group_id == position_id)
            .group_by(Vacancy.id)
            .order_by(Vacancy.id)
        )
    ).all()
    return _digest([(int(vacancy_id), int(revision)) for vacancy_id, revision in rows])


async def existing_fingerprints(session: AsyncSession, position_ids: set[int]) -> dict[int, str]:
    if not position_ids:
        return {}
    return dict(
        (
            await session.execute(
                select(FeedReviewMark.position_id, FeedReviewMark.fingerprint).where(
                    FeedReviewMark.position_id.in_(position_ids)
                )
            )
        ).all()
    )


async def reviewed(session: AsyncSession, position_id: int) -> bool:
    mark = await session.get(FeedReviewMark, position_id)
    if mark is None:
        return False
    return mark.fingerprint == await members_fingerprint(session, position_id)


async def mark(session: AsyncSession, position_id: int, run_id: int | None) -> FeedReviewMark:
    fingerprint = await members_fingerprint(session, position_id)
    stmt = insert(FeedReviewMark).values(
        position_id=position_id,
        last_run_id=run_id,
        reviewed_at=datetime.now(UTC),
        fingerprint=fingerprint,
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[FeedReviewMark.position_id],
            set_={
                "last_run_id": run_id,
                "reviewed_at": datetime.now(UTC),
                "fingerprint": fingerprint,
            },
        )
    )
    return await session.get_one(FeedReviewMark, position_id)
