"""Keeping positions in step with their vacancies (spec 027 §2).

A new vacancy gets its own position (spec 006 §2); after its metadata, link state or position
changes, the position's merged metadata is recomputed (006 §3.4) and new company spellings are
attached to the registry (021 §3.1). Writers say what they changed — `new_vacancy`, `touch`,
`touch_groups` — and call `apply` at the end of the operation, before the commit.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from vacancy_aggregator.companies.registry import ensure_sync
from vacancy_aggregator.db.models import Vacancy, VacancyGroup
from vacancy_aggregator.domain import merge as merging

_KEY = "position_sync"


@dataclass
class _Pending:
    vacancies: list[Vacancy] = field(default_factory=list)
    groups: set[int] = field(default_factory=set)


def _pending(session: Session | AsyncSession) -> _Pending:
    pending: _Pending = session.info.setdefault(_KEY, _Pending())
    return pending


def company_of(vacancy: Vacancy) -> Any:
    return {**(vacancy.source_metadata or {}), **(vacancy.manual_metadata or {})}.get("company")


def new_vacancy(session: Session | AsyncSession, vacancy: Vacancy) -> None:
    """Add a vacancy with its own position (when it has none yet)."""
    if vacancy.group_id is None and vacancy.group is None:
        merged = merging.merge([merging.member_of(vacancy)])
        vacancy.group = VacancyGroup(
            canonical=vacancy, merged=merged.metadata, confirmed_metadata=merged.confirmed
        )
    session.add(vacancy)
    _pending(session).vacancies.append(vacancy)


def touch(session: Session | AsyncSession, *vacancies: Vacancy) -> None:
    """The vacancies' metadata, link state or position changed: their positions (as of `apply`)
    are recomputed and their companies attached."""
    _pending(session).vacancies.extend(vacancies)


def touch_groups(session: Session | AsyncSession, *group_ids: int | None) -> None:
    """The positions' membership, resolutions or canonical vacancy changed."""
    _pending(session).groups.update(g for g in group_ids if g is not None)


def refresh_sync(session: Session, group_id: int) -> merging.Merged | None:
    """Recompute the position's metadata from its vacancies (spec 006 §3.4). Resolutions taking
    the value of a vacancy that left are dropped (§3.3)."""
    group = session.get(VacancyGroup, group_id)
    if group is None:
        return None
    vacancies = session.scalars(
        select(Vacancy).where(Vacancy.group_id == group_id).order_by(Vacancy.id)
    ).all()
    ids = {v.id for v in vacancies}
    resolutions = {
        k: r for k, r in (group.resolutions or {}).items() if "from" not in r or r["from"] in ids
    }
    if resolutions != group.resolutions:
        group.resolutions = resolutions
    merged = merging.merge(
        [merging.member_of(v) for v in vacancies], group.canonical_vacancy_id, resolutions
    )
    for name, value in (
        ("merged", merged.metadata),
        ("confirmed_metadata", merged.confirmed),
        ("conflicts", merged.conflicts),
        ("merged_stale", False),
    ):
        if getattr(group, name) != value:
            setattr(group, name, value)
    return merged


def apply_sync(session: Session) -> None:
    """Recompute the touched positions and attach new company spellings."""
    session.flush()
    pending: _Pending | None = session.info.pop(_KEY, None)
    if pending is None:
        return
    groups = set(pending.groups)
    companies = []
    for vacancy in pending.vacancies:
        state = inspect(vacancy)
        if state.deleted or state.was_deleted or state.transient:
            continue
        groups.add(vacancy.group_id)
        companies.append(company_of(vacancy))
    for group_id in sorted(g for g in groups if g is not None):
        merged = refresh_sync(session, group_id)
        if merged is not None:
            companies.append(merged.metadata.get("company"))
    if any(isinstance(c, str) and c.strip() for c in companies):
        ensure_sync(session, companies)
    session.flush()


async def apply(session: AsyncSession) -> None:
    await session.run_sync(apply_sync)
