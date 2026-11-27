"""What the feed, the vacancy card and the bulk actions read and change (spec 001 §5.3, §8;
027 §3.1): the queries behind `api/routes/vacancies.py`, which only shapes the answers."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CompoundSelect, Row, Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.db.models import (
    Application,
    CompanyName,
    CvVariant,
    FeedView,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain import groups, publications
from vacancy_aggregator.domain.feed import (
    FeedFilters,
    Sort,
    base_select,
    match_select,
    paged_select,
)
from vacancy_aggregator.similarity.search import stale_condition


async def sources_by_id(session: AsyncSession) -> dict[str, Source]:
    return {s.id: s for s in await session.scalars(select(Source))}


def origin_of(vacancy: Vacancy, field: str) -> str:
    """Where one metadata value of a vacancy came from (spec 052 §3.10)."""
    if field in (vacancy.manual_metadata or {}):
        return "manual"
    origin = (vacancy.metadata_origin or {}).get(field)
    return str(origin) if origin in ("platform", "extracted", "llm") else "platform"


def position_origins(group: VacancyGroup, members: list[Vacancy]) -> dict[str, str]:
    """The origin of every merged field of a position: its source, manual, mixed or missing."""
    out: dict[str, str] = {}
    by_id = {v.id: v for v in members}
    for field in group.merged or {}:
        resolution = (group.resolutions or {}).get(field)
        if isinstance(resolution, dict):
            if resolution.get("from") is not None:
                vacancy = by_id.get(int(resolution["from"]))
                if vacancy is not None:
                    out[field] = origin_of(vacancy, field)
                    continue
            if "value" in resolution:
                out[field] = "manual"
                continue
        origins = {
            origin_of(vacancy, field)
            for vacancy in members
            if field in (vacancy.effective_metadata or {})
        }
        if not origins:
            out[field] = "missing"
        elif len(origins) == 1:
            out[field] = next(iter(origins))
        else:
            out[field] = "mixed"
    for field in group.merged or {}:
        out.setdefault(field, "missing")
    return out


@dataclass
class ItemContext:
    """What feed items show besides the vacancy itself."""

    sources: dict[str, Source]
    sizes: dict[int, int]
    positions: dict[int, VacancyGroup]
    applications: dict[int, Application]  # by group
    pending_groups: set[int]
    seen_at: datetime | None
    # The vacancies of groups of two and more: (id, link_pending), by group.
    members: dict[int, list[tuple[int, bool]]]
    # Spec 048 §3.3: the first and last publication of each position, by group.
    publications: dict[int, publications.GroupPublication]

    def compare_with(self, vacancy: Vacancy) -> int | None:
        """Who to compare a vacancy with from the feed (spec 004 §3.3): an unconfirmed one of its
        group, else the canonical one, else any other; None — it is alone."""
        others = [m for m in self.members.get(vacancy.group_id, []) if m[0] != vacancy.id]
        if not others:
            return None
        if not vacancy.link_pending:
            pending = [i for i, p in others if p]
            if pending:
                return pending[0]
        canonical = self.positions[vacancy.group_id].canonical_vacancy_id
        return canonical if any(i == canonical for i, _ in others) else others[0][0]


async def item_context(
    session: AsyncSession, vacancies: list[Vacancy], feed_key: str | None = None
) -> ItemContext:
    sources = await sources_by_id(session)
    group_ids = {v.group_id for v in vacancies}
    sizes = await groups.group_sizes(session, group_ids)
    positions = {
        g.id: g
        for g in await session.scalars(select(VacancyGroup).where(VacancyGroup.id.in_(group_ids)))
    }
    # A position's application is shown on all its vacancies (spec 002 §3 p.8).
    by_group: dict[int, Application] = {}
    for a, group_id in (
        await session.execute(
            select(Application, Vacancy.group_id)
            .join(Vacancy, Vacancy.id == Application.vacancy_id)
            .where(Vacancy.group_id.in_(group_ids))
            .order_by(Application.applied_at.desc(), Application.id.desc())
        )
    ).all():  # the earliest one of a group wins, like in domain.applications.get_application
        by_group[group_id] = a
    pending_groups = set(
        await session.scalars(
            select(Vacancy.group_id).where(Vacancy.group_id.in_(group_ids), Vacancy.link_pending)
        )
    )
    seen_at = None
    if feed_key is not None:
        seen_at = await session.scalar(
            select(FeedView.last_viewed_at).where(FeedView.feed_key == feed_key)
        )
    members: dict[int, list[tuple[int, bool]]] = {}
    if multi := {g for g, n in sizes.items() if n > 1}:
        for vacancy_id, group_id, pending in await session.execute(
            select(Vacancy.id, Vacancy.group_id, Vacancy.link_pending)
            .where(Vacancy.group_id.in_(multi))
            .order_by(Vacancy.id)
        ):
            members.setdefault(group_id, []).append((vacancy_id, pending))
    return ItemContext(
        sources,
        sizes,
        positions,
        by_group,
        pending_groups,
        seen_at,
        members,
        await publications.group_publications(session, group_ids),
    )


async def feed_rows(
    session: AsyncSession,
    filters: FeedFilters,
    sort: Sort,
    cursor: str | None,
    limit: int,
    *,
    ascending: bool,
) -> tuple[list[Row[Any]], Sort, int | None]:
    """A page of the feed (one row more, to tell if there is a next page), the sort used and,
    on the first page, the number of filtered vacancies. Raises `QuerySyntaxError` /
    `ValueError` for a bad search query or cursor."""
    stmt, sort = paged_select(filters, sort, cursor, limit, ascending=ascending)
    # The match range scores every filtered vacancy anyway: count them in the same pass
    # instead of scoring them all again (spec 011 §6.8).
    counted = cursor is None and filters.filters_by_match
    if counted:
        stmt = stmt.add_columns(func.count().over().label("total"))
    rows = list((await session.execute(stmt)).all())
    total = None
    if cursor is None:
        total = (rows[0].total if rows else 0) if counted else await feed_total(session, filters)
    return rows, sort, total


async def feed_total(session: AsyncSession, filters: FeedFilters) -> int | None:
    return await session.scalar(base_select(filters, func.count(Vacancy.id)))


async def match_page_ids(
    session: AsyncSession, filters: FeedFilters, offset: int, limit: int, *, ascending: bool
) -> tuple[list[int], int | None]:
    """Ids of a page sorted by the score (spec 011 §6.8), one more to tell if there is a next
    page, and the number of filtered vacancies (None past the end). Raises `QuerySyntaxError`
    for a bad search query."""
    rows = (await session.execute(match_select(filters, offset, limit, ascending))).all()
    return [r.id for r in rows], rows[0].total if rows else None


async def vacancies_by_id(session: AsyncSession, ids: Iterable[int]) -> dict[int, Vacancy]:
    return {v.id: v for v in await session.scalars(select(Vacancy).where(Vacancy.id.in_(ids)))}


async def members_by_group(session: AsyncSession, group_ids: set[int]) -> dict[int, list[Vacancy]]:
    out: dict[int, list[Vacancy]] = {}
    for vacancy in await session.scalars(
        select(Vacancy).where(Vacancy.group_id.in_(group_ids)).order_by(Vacancy.id)
    ):
        out.setdefault(vacancy.group_id, []).append(vacancy)
    return out


async def merged_by_group(session: AsyncSession, group_ids: set[int]) -> dict[int, dict[str, Any]]:
    return dict(
        (
            await session.execute(
                select(VacancyGroup.id, VacancyGroup.merged).where(VacancyGroup.id.in_(group_ids))
            )
        ).all()
    )


async def mark_seen(session: AsyncSession, feed_key: str) -> None:
    now = datetime.now(UTC)
    stmt = insert(FeedView).values(feed_key=feed_key, last_viewed_at=now)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[FeedView.feed_key], set_={"last_viewed_at": now})
    )


async def reload(session: AsyncSession, vacancy: Vacancy) -> None:
    """Fresh values of the vacancy (generated columns after an edit)."""
    await session.refresh(vacancy)


async def company_names(session: AsyncSession, company_id: int) -> list[str]:
    return list(
        await session.scalars(
            select(CompanyName.name)
            .where(CompanyName.company_id == company_id)
            .order_by(CompanyName.id)
        )
    )


async def variants_for(session: AsyncSession, vacancy_id: int) -> list[CvVariant]:
    """Resume variants made for the vacancy."""
    return list(
        await session.scalars(
            select(CvVariant).where(CvVariant.vacancy_id == vacancy_id).order_by(CvVariant.id)
        )
    )


async def matching_ids(
    session: AsyncSession, filters: FeedFilters, whole_groups: bool
) -> list[int]:
    """Vacancies matching the filters (bulk delete); `whole_groups` adds the rest of their
    positions in a deduplicated feed. Raises `QuerySyntaxError`."""
    matched = base_select(filters, Vacancy.id)
    query: Select[Any] | CompoundSelect[Any] = matched
    if whole_groups and filters.deduplicated:
        in_groups = select(Vacancy.id).where(
            Vacancy.group_id.in_(base_select(filters, Vacancy.group_id).scalar_subquery())
        )
        query = matched.union(in_groups)
    return list(await session.scalars(query))


async def hide_matching(
    session: AsyncSession,
    filters: FeedFilters,
    *,
    dry_run: bool,
    reasons: Sequence[str] | None = None,
) -> int:
    """Hide the positions of the vacancies matching the filters (spec §8.3): a whole group is
    hidden, hidden ones stay as they are. `reasons` are set on every position hidden now
    (spec 029 §3.2). Returns how many positions. Raises `QuerySyntaxError`."""
    matched = base_select(filters, VacancyGroup.id).where(VacancyGroup.hidden.is_(False))
    group_ids = list(await session.scalars(matched.distinct()))
    if not dry_run and group_ids:
        for group in list(
            await session.scalars(select(VacancyGroup).where(VacancyGroup.id.in_(group_ids)))
        ):
            groups.set_hidden(group, True)
            if reasons is not None:
                group.hide_reasons = list(dict.fromkeys(reasons))
            await groups.ensure_snapshot(session, group, fresh=True)
        await session.flush()
    return len(group_ids)


@dataclass
class DedupCounts:
    pending_groups: int
    stale: int
    total: int


async def dedup_counts(
    session: AsyncSession, dedup: DedupSettings, source_id: str | None = None
) -> DedupCounts:
    """`source_id`: only the groups to confirm that have vacancies of this source (004 §4)."""
    pending_groups = select(Vacancy.group_id).where(Vacancy.link_pending)
    if source_id is not None:
        pending_groups = select(Vacancy.group_id).where(
            Vacancy.source_id == source_id, Vacancy.group_id.in_(pending_groups.scalar_subquery())
        )
    pending = await session.scalar(
        select(func.count(func.distinct(pending_groups.subquery().c.group_id)))
    )
    stale = await session.scalar(
        select(func.count()).select_from(Vacancy).where(stale_condition(dedup))
    )
    total = await session.scalar(select(func.count()).select_from(Vacancy))
    return DedupCounts(pending or 0, stale or 0, total or 0)
