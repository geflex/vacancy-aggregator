"""The feed snapshot of a review run: which positions, in which order (spec 052 §3.1)."""

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.chat.config import FeedReviewSettings
from vacancy_aggregator.db.models import (
    FeedReviewAction,
    FeedReviewItem,
    Source,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain import vacancy_views
from vacancy_aggregator.domain.feed import FeedFilters, Sort
from vacancy_aggregator.feed_review import links, marks
from vacancy_aggregator.feed_review import target as targets

PAGE = 100
SNIPPET_CHARS = 300


@dataclass(frozen=True)
class SnapshotItem:
    position_id: int
    target: targets.Target | None
    data: dict[str, Any]
    state: str = "new"
    skip_reason: str | None = None


@dataclass(frozen=True)
class Snapshot:
    items: list[SnapshotItem] = field(default_factory=list)
    skipped_reviewed: int = 0
    skipped_pending: int = 0
    remaining: int = 0
    total: int | None = None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _snippet(vacancy: Vacancy) -> str:
    text = (vacancy.effective_description or "").strip()
    return text[:SNIPPET_CHARS] + ("…" if len(text) > SNIPPET_CHARS else "")


def _members_data(members: list[Vacancy], sources: dict[str, Source]) -> list[dict[str, Any]]:
    out = []
    for vacancy in members:
        source = sources.get(vacancy.source_id)
        out.append(
            {
                "id": vacancy.id,
                "source_id": vacancy.source_id,
                "source_name": source.name if source else vacancy.source_id,
                "platform": source.platform if source else "unknown",
                "title": vacancy.effective_title,
                "url": vacancy.url,
                "published_at": _iso(vacancy.published_at),
                "contacts": targets.group_contacts([vacancy]),
            }
        )
    return out


def _snapshot_data(
    group: VacancyGroup,
    members: list[Vacancy],
    sources: dict[str, Source],
    target: targets.Target | None,
    contacts: list[str],
) -> dict[str, Any]:
    by_id = {v.id: v for v in members}
    canonical = (
        by_id.get(group.canonical_vacancy_id) if group.canonical_vacancy_id is not None else None
    )
    shown = (target and by_id.get(target.vacancy_id)) or canonical or members[0]
    merged = group.merged or {}
    return {
        "position_id": group.id,
        "title": shown.effective_title,
        "company": merged.get("company"),
        "source_id": shown.source_id,
        "source_name": sources[shown.source_id].name
        if shown.source_id in sources
        else shown.source_id,
        "platform": sources[shown.source_id].platform if shown.source_id in sources else "unknown",
        "url": shown.url,
        "snippet": _snippet(shown),
        "members": _members_data(members, sources),
        "priority": group.priority,
        "notes": group.notes,
        "hidden": group.hidden,
        "metadata": merged,
        "metadata_origins": vacancy_views.position_origins(group, members),
        "contacts": contacts,
        "target": targets.target_data(target, contacts),
    }


def _reviewed_filter(filters: FeedFilters) -> FeedFilters:
    """The snapshot is only visible, non-archived positions without an application."""
    return replace(
        filters,
        visibility="visible",
        show_archived=False,
        has_application=False,
        dedup=False,
    )


async def _page(
    session: AsyncSession,
    filters: FeedFilters,
    sort: Sort,
    order: str,
    cursor: str | None,
    offset: int,
) -> tuple[list[Vacancy], str | None, int | None]:
    """One page in feed order and the cursor/offset for the next one."""
    if sort == "match" and filters.mine:
        ids, total = await vacancy_views.match_page_ids(
            session, filters, offset, PAGE, ascending=order == "asc"
        )
        by_id = await vacancy_views.vacancies_by_id(session, ids[:PAGE])
        return [by_id[i] for i in ids[:PAGE] if i in by_id], None, total
    rows, _, total = await vacancy_views.feed_rows(
        session, filters, sort, cursor, PAGE, ascending=order == "asc"
    )
    more = len(rows) > PAGE
    next_cursor = None
    if more:
        from vacancy_aggregator.domain.feed import encode_cursor

        last = rows[PAGE - 1]
        data: dict[str, Any] = {"k": last.sort_key.isoformat(), "id": last.Vacancy.id}
        if sort == "priority":
            data["p"] = last.prio
        next_cursor = encode_cursor(data)
    return [row.Vacancy for row in rows[:PAGE]], next_cursor, total


async def _pending_positions(session: AsyncSession, group_ids: set[int]) -> set[int]:
    """Positions whose decision in any run is still open (spec 054 §3.2)."""
    if not group_ids:
        return set()
    pending = set(
        await session.scalars(
            select(FeedReviewItem.position_id)
            .join(FeedReviewAction, FeedReviewAction.item_id == FeedReviewItem.id)
            .where(
                FeedReviewItem.position_id.in_(group_ids),
                FeedReviewAction.status == "pending",
            )
        )
    )
    waiting = set(
        await session.scalars(
            select(FeedReviewItem.position_id).where(
                FeedReviewItem.position_id.in_(group_ids),
                FeedReviewItem.state == "waiting",
            )
        )
    )
    return pending | waiting


async def create(
    session: AsyncSession,
    filters: FeedFilters,
    settings: FeedReviewSettings,
    *,
    sort: Sort = "published",
    order: str = "desc",
) -> Snapshot:
    """Collect at most `max_items` positions in feed order, skipping reviewed and open ones."""
    f = _reviewed_filter(filters)
    seen: set[int] = set()
    accepted: list[SnapshotItem] = []
    skipped_reviewed = 0
    skipped_pending = 0
    total: int | None = None
    cursor: str | None = None
    offset = 0
    exhausted = False
    while not exhausted and len(accepted) < settings.max_items:
        vacancies, next_cursor, page_total = await _page(session, f, sort, order, cursor, offset)
        if total is None:
            total = page_total
        if not vacancies:
            break
        candidates: list[Vacancy] = []
        for vacancy in vacancies:
            if vacancy.group_id in seen:
                continue
            seen.add(vacancy.group_id)
            candidates.append(vacancy)
        group_ids = {v.group_id for v in candidates}
        groups = {
            g.id: g
            for g in await session.scalars(
                select(VacancyGroup).where(VacancyGroup.id.in_(group_ids))
            )
        }
        all_members: dict[int, list[Vacancy]] = {}
        for vacancy in await session.scalars(
            select(Vacancy).where(Vacancy.group_id.in_(group_ids)).order_by(Vacancy.id)
        ):
            all_members.setdefault(vacancy.group_id, []).append(vacancy)
        source_ids = {v.source_id for members in all_members.values() for v in members}
        sources = {
            s.id: s for s in await session.scalars(select(Source).where(Source.id.in_(source_ids)))
        }
        old = await marks.existing_fingerprints(session, group_ids)
        pending = await _pending_positions(session, group_ids)
        for candidate in candidates:
            if len(accepted) >= settings.max_items:
                break
            if candidate.group_id in pending:
                skipped_pending += 1
                continue
            group = groups[candidate.group_id]
            members = all_members.get(group.id, [candidate])
            fingerprint = await marks.members_fingerprint(session, group.id)
            if settings.skip_reviewed and old.get(group.id) == fingerprint:
                skipped_reviewed += 1
                continue
            target = targets.choose(members, sources, group)
            contacts = targets.group_contacts(members)
            data = _snapshot_data(group, members, sources, target, contacts)
            skip_reason = None
            state = "new"
            hh_present = any(
                links.is_hh(
                    v.url,
                    sources[v.source_id].platform if v.source_id in sources else None,
                )
                for v in members
            )
            if (
                target is not None
                and not hh_present
                and links.is_linkedin(
                    target.url,
                    (group.merged or {}),
                    next(
                        (v.effective_description for v in members if v.id == target.vacancy_id),
                        None,
                    ),
                )
            ):
                state, skip_reason = "skipped", "ссылка на LinkedIn"
                data["skip_reason"] = skip_reason
            accepted.append(SnapshotItem(group.id, target, data, state, skip_reason))
        if sort == "match" and f.mine:
            offset += PAGE
            exhausted = len(vacancies) < PAGE
        else:
            cursor = next_cursor
            exhausted = cursor is None
        if settings.max_items <= 0:
            break
    remaining = max(0, (total or 0) - len(accepted) - skipped_reviewed - skipped_pending)
    return Snapshot(accepted, skipped_reviewed, skipped_pending, remaining, total)
