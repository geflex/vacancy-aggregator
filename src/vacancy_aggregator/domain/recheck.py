"""Vacancies to open again by their own links (spec 036 §4).

A saved feed filter set (spec 001 §8.2) selects positions; every vacancy of such a position,
not archived, is due when its last check is older than the common recheck interval.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, get_origin
from urllib.parse import parse_qsl

from pydantic import ValidationError
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.db.models import Exclusion, SavedFilter, Vacancy, VacancyGroup
from vacancy_aggregator.domain import feed, skill_match, stats
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.domain.feed import FeedQuery
from vacancy_aggregator.matching.query import QuerySyntaxError
from vacancy_aggregator.skills import get_skill_store

log = logging.getLogger(__name__)


def parse_saved_query(query: str) -> FeedQuery | None:
    """A saved feed query as `FeedQuery`; None for an unreadable one.

    Paging and sorting keys (`sort`, `order`, `cursor`, `limit`) are not filters and are ignored.
    """
    values: dict[str, list[str]] = {}
    for key, value in parse_qsl(query, keep_blank_values=False):
        values.setdefault(key, []).append(value)
    data: dict[str, Any] = {}
    for key, items in values.items():
        field = FeedQuery.model_fields.get(key)
        if field is None:
            continue
        if get_origin(field.annotation) is list:
            data[key] = items
        else:
            data[key] = items[-1]
    try:
        return FeedQuery.model_validate(data)
    except ValidationError as exc:
        log.warning("saved filter set has an invalid query %r: %s", query, exc)
        return None


async def filters_of(
    session: AsyncSession, settings: Settings, query: FeedQuery
) -> feed.FeedFilters:
    """The set's filters with what the feed route resolves: «my skills» and expired positions."""
    filters = query.to_filters()
    if query.expired_on is not None:
        day = query.expired_on
        expired = await stats.expired_positions(session, settings, day, day)
        filters.group_ids = sorted(expired.get(day, ()))
    mine = await ranking_experience(
        session, get_skill_store().load(), query.rank_by, query.rank_document
    )
    filters.mine, filters.match_floor = mine, skill_match.match_floor(settings)
    return filters


async def due_by_sets(
    session: AsyncSession,
    source_id: str,
    settings: Settings,
    *,
    now: datetime,
    interval: timedelta,
    limit: int,
) -> list[Vacancy]:
    """Vacancies of the source in positions of the selected sets, not archived, due for a check.

    The longest unchecked first. A missing set (deleted) is skipped; a broken query too.
    """
    if not settings.collection.recheck_sets or limit <= 0:
        return []
    rows = (
        await session.execute(
            select(SavedFilter.id, SavedFilter.query).where(
                SavedFilter.id.in_(settings.collection.recheck_sets)
            )
        )
    ).all()
    found = {row.id for row in rows}
    missing = set(settings.collection.recheck_sets) - found
    if missing:
        log.warning("recheck sets not found, ignored: %s", sorted(missing))
    group_ids: set[int] = set()
    for row in rows:
        query = parse_saved_query(row.query)
        if query is None:
            continue
        try:
            filters = await filters_of(session, settings, query)
            stmt = feed.base_select(filters, VacancyGroup.id).distinct()
            group_ids.update(await session.scalars(stmt))
        except QuerySyntaxError as exc:
            log.warning("saved filter set %s has a broken search query: %s", row.id, exc)
    if not group_ids:
        return []
    due = or_(Vacancy.checked_at.is_(None), Vacancy.checked_at <= now - interval)
    return list(
        await session.scalars(
            select(Vacancy)
            .where(
                Vacancy.source_id == source_id,
                Vacancy.creation_method == "collected",
                Vacancy.group_id.in_(group_ids),
                Vacancy.is_archived.is_(False),
                ~exists().where(
                    Exclusion.source_id == Vacancy.source_id,
                    Exclusion.external_id == Vacancy.external_id,
                ),
                due,
            )
            .order_by(Vacancy.checked_at.asc().nulls_first(), Vacancy.id)
            .limit(limit)
        )
    )
