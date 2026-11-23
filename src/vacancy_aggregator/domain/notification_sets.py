"""New vacancies of a run grouped by saved feed filter sets (spec 038 §4).

The query of a set is the feed's own (001 §8.2): the same visibility, position dedup and «my
skills». The built-in «Все» set goes last and matches every new vacancy.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.cv.match import Match
from vacancy_aggregator.db.models import SavedFilter, Vacancy
from vacancy_aggregator.domain import feed, recheck, skill_match
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.matching.query import QuerySyntaxError
from vacancy_aggregator.skills import get_skill_store

log = logging.getLogger(__name__)

ALL_SET_NAME = "Все"
# How many vacancies of a set the context carries; the message limit is the template's (039 §5.2).
CONTEXT_LIMIT = 500


@dataclass(frozen=True)
class SummaryItem:
    """A vacancy of a set's list and its skill match (011 §6); none — no score."""

    vacancy_id: int
    score: int | None


@dataclass(frozen=True)
class SetSummary:
    """A block of the notification: the set, its full count and all its vacancies (039 §5.2)."""

    name: str
    count: int
    # How many of them are not hidden by dedup of the earlier sets.
    available: int = 0
    id: int | None = None  # none for the built-in «Все»
    # The default message limit of this set (spec 039 §3.1); the template may ignore it.
    max_items: int = 10
    items: list[SummaryItem] = field(default_factory=list)


def _ordered(
    matched: Sequence[int], scores: dict[int, Match | None], order: dict[int, int]
) -> list[SummaryItem]:
    """By skill match, highest first; unscored last; equal scores keep the run's order."""

    def key(vacancy_id: int) -> tuple[int, int]:
        match = scores.get(vacancy_id)
        return (-1 if match is None else -match.score, order.get(vacancy_id, len(order)))

    items: list[SummaryItem] = []
    for vacancy_id in sorted(matched, key=key):
        match = scores.get(vacancy_id)
        items.append(SummaryItem(vacancy_id, match.score if match is not None else None))
    return items


async def _set_matches(
    session: AsyncSession, settings: Settings, query: feed.FeedQuery, new_ids: list[int]
) -> tuple[list[int], dict[int, Match | None]]:
    """The new vacancies of a saved set's query and their scores by the set's ranking."""
    filters = await recheck.filters_of(session, settings, query)
    stmt = feed.base_select(filters, Vacancy.id).where(Vacancy.id.in_(new_ids))
    matched = list(dict.fromkeys(await session.scalars(stmt)))
    scores = await skill_match.page_matches(session, matched, filters.mine, filters.match_floor)
    return matched, scores


async def _all_matches(
    session: AsyncSession, settings: Settings, new_ids: list[int]
) -> tuple[list[int], dict[int, Match | None]]:
    """«Все» with the feed's own rules: visible positions, one card per position (039 §4.4)."""
    filters = feed.FeedFilters()
    mine = await ranking_experience(session, get_skill_store().load())
    filters.mine, filters.match_floor = mine, skill_match.match_floor(settings)
    stmt = feed.base_select(filters, Vacancy.id).where(Vacancy.id.in_(new_ids))
    matched = list(dict.fromkeys(await session.scalars(stmt)))
    scores = await skill_match.page_matches(session, matched, mine, filters.match_floor)
    return matched, scores


async def set_summaries(
    session: AsyncSession, settings: Settings, new_ids: Sequence[int]
) -> list[SetSummary]:
    """Blocks of the notification in the configured order, then «Все» (spec 038 §4).

    A deleted or unreadable set is skipped: the run and the other sets are not affected.
    """
    cfg = settings.notifications
    ordered_ids = list(dict.fromkeys(new_ids))
    if not ordered_ids:
        return []

    rows = (
        await session.execute(
            select(SavedFilter.id, SavedFilter.name, SavedFilter.query).where(
                SavedFilter.id.in_([item.id for item in cfg.sets])
            )
        )
    ).all()
    by_id = {row.id: row for row in rows}
    missing = {item.id for item in cfg.sets} - set(by_id)
    if missing:
        log.warning("notification sets not found, ignored: %s", sorted(missing))

    summaries: list[SetSummary] = []
    # Every set's full match list, not only the listed part: dedup of the next sets uses it.
    seen: set[int] = set()
    order = {vacancy_id: i for i, vacancy_id in enumerate(ordered_ids)}

    def add(
        name: str,
        matched: list[int],
        scores: dict[int, Match | None],
        limit: int,
        set_id: int | None,
    ) -> None:
        count = len(matched)
        if not count or limit == 0:
            # `max_items: 0`: no block, no count, no dedup participation (spec 039 §3.1).
            return
        available = [
            item
            for item in _ordered(matched, scores, order)
            if not cfg.dedupe_sets or item.vacancy_id not in seen
        ]
        summaries.append(
            SetSummary(
                name=name,
                count=count,
                available=len(available),
                id=set_id,
                max_items=limit,
                items=available[:CONTEXT_LIMIT],
            )
        )
        if cfg.dedupe_sets:
            seen.update(matched)

    for item in cfg.sets:
        row = by_id.get(item.id)
        if row is None:
            continue
        query = recheck.parse_saved_query(row.query)
        if query is None:
            continue
        try:
            async with session.begin_nested():
                matched, scores = await _set_matches(session, settings, query, ordered_ids)
        except QuerySyntaxError as exc:
            log.warning("notification set %s has a broken search query: %s", row.id, exc)
            continue
        except Exception:
            # One bad set must not take the run or the other sets down (spec 038 §4.1).
            log.exception("notification set %s failed, skipped", row.id)
            continue
        add(row.name, matched, scores, item.max_items, row.id)

    all_ids, all_scores = await _all_matches(session, settings, ordered_ids)
    add(ALL_SET_NAME, all_ids, all_scores, cfg.all_max_items, None)
    return summaries
