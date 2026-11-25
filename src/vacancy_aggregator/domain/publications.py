"""Publication dates of a vacancy and of its position (spec 048).

A vacancy keeps the earliest and the latest platform date it was ever seen with (§3.1). A
position's dates are the extremes over its vacancies (§3.3): the date it was first published and
the date it was last published, each with the source that gave it. They are computed by queries,
not stored on the position: linking, unlinking and deletion change the group, and the dates must
follow it without a recount hook.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vacancy_aggregator.db.models import Vacancy


@dataclass(frozen=True)
class GroupPublication:
    """The position's first and last publication, each with the vacancy that gave it."""

    first_at: datetime
    first_source_id: str
    last_at: datetime
    last_source_id: str


def remember(vacancy: Vacancy, published_at: datetime | None) -> None:
    """Extend the platform publication range of the vacancy; `None` changes nothing (§3.1).

    A date that moved either way (a republication or a parsing fix) widens the range, never
    narrows it. The date stored before this collection counts too: an existing range is kept.
    """
    if published_at is None:
        return
    known = vacancy.published_at
    firsts = [d for d in (vacancy.first_published_at, known) if d is not None] + [published_at]
    lasts = [d for d in (vacancy.last_published_at, known) if d is not None] + [published_at]
    vacancy.first_published_at = min(firsts)
    vacancy.last_published_at = max(lasts)


def _group_dates(column: str, latest: bool, *, fallback: bool) -> ColumnElement[datetime | None]:
    """The extreme of one date column over the vacancy's position.

    With `fallback` the date the position was discovered stands in only when it has no platform
    date at all (§3.3): a duplicate without a date must not win over another one's real date.
    """
    member = aliased(Vacancy)
    aggregate = func.max if latest else func.min
    dates = aggregate(getattr(member, column))
    platform = select(dates).where(member.group_id == Vacancy.group_id).scalar_subquery()
    if not fallback:
        return platform
    seen = (
        select(aggregate(member.first_seen_at))
        .where(member.group_id == Vacancy.group_id)
        .scalar_subquery()
    )
    return func.coalesce(platform, seen)


def first_published() -> ColumnElement[datetime | None]:
    """The position's first publication for display and sorting (§3.3, §4.2)."""
    return _group_dates("first_published_at", False, fallback=True)


def last_published() -> ColumnElement[datetime | None]:
    """The position's last publication for display and sorting (§3.3, §4.2)."""
    return _group_dates("last_published_at", True, fallback=True)


def first_platform() -> ColumnElement[datetime | None]:
    """The position's first platform date, no discovery fallback — for filters (§4.3)."""
    return _group_dates("first_published_at", False, fallback=False)


def last_platform() -> ColumnElement[datetime | None]:
    """The position's last platform date, no discovery fallback — for filters (§4.3)."""
    return _group_dates("last_published_at", True, fallback=False)


def _missing(column: str) -> ColumnElement[bool]:
    """No vacancy of the position has this platform date (§4.3 «не задано»)."""
    member = aliased(Vacancy)
    return (
        ~select(member.id)
        .where(member.group_id == Vacancy.group_id, getattr(member, column).is_not(None))
        .exists()
    )


def first_missing() -> ColumnElement[bool]:
    return _missing("first_published_at")


def last_missing() -> ColumnElement[bool]:
    return _missing("last_published_at")


@dataclass(frozen=True)
class _MemberDates:
    id: int
    source_id: str
    first_published_at: datetime | None
    last_published_at: datetime | None
    first_seen_at: datetime


def _extreme(
    members: list[_MemberDates], column: str, latest: bool
) -> tuple[_MemberDates, datetime] | None:
    """The member giving the earliest/latest value, the smaller id on a tie; None — no dates."""
    dated = [m for m in members if getattr(m, column) is not None]
    if not dated:
        return None
    # A tie takes the smaller id: the earliest date — by id ascending, the latest — descending.
    member = (max if latest else min)(
        dated, key=lambda m: (getattr(m, column), -m.id if latest else m.id)
    )
    return member, getattr(member, column)


async def group_publications(
    session: AsyncSession, group_ids: Iterable[int]
) -> dict[int, GroupPublication]:
    """The dates of these positions, one query over their vacancies (§3.3)."""
    ids = {g for g in group_ids if g is not None}
    if not ids:
        return {}
    rows = await session.execute(
        select(
            Vacancy.id,
            Vacancy.group_id,
            Vacancy.source_id,
            Vacancy.first_published_at,
            Vacancy.last_published_at,
            Vacancy.first_seen_at,
        )
        .where(Vacancy.group_id.in_(ids))
        .order_by(Vacancy.id)
    )
    by_group: dict[int, list[_MemberDates]] = {}
    for row in rows.all():
        by_group.setdefault(row.group_id, []).append(
            _MemberDates(
                id=row.id,
                source_id=row.source_id,
                first_published_at=row.first_published_at,
                last_published_at=row.last_published_at,
                first_seen_at=row.first_seen_at,
            )
        )
    result: dict[int, GroupPublication] = {}
    for group_id, members in by_group.items():
        first = _extreme(members, "first_published_at", latest=False) or _extreme(
            members, "first_seen_at", latest=False
        )
        last = _extreme(members, "last_published_at", latest=True) or _extreme(
            members, "first_seen_at", latest=True
        )
        if first is None or last is None:
            continue
        first_member, first_at = first
        last_member, last_at = last
        result[group_id] = GroupPublication(
            first_at=first_at,
            first_source_id=first_member.source_id,
            last_at=last_at,
            last_source_id=last_member.source_id,
        )
    return result
