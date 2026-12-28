"""The lists a run leaves behind (spec 039 §4): saving, the history and the digest input."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies import registry
from vacancy_aggregator.db.models import Run, RunVacancy, Vacancy


@dataclass
class NewVacancy:
    """A vacancy of a run's list: the snapshot and what happened to it.

    The first five positional fields stay in the old order (id, title, company, salary, url):
    the context builders and the tests construct it the same way. A vacancy both updated and
    returned is one snapshot with two flags.
    """

    id: int
    title: str
    company: str | None = None
    salary: str | None = None
    url: str | None = None
    published_at: datetime | None = None
    first_seen_at: datetime | None = None
    changed_at: datetime | None = None
    auto_linked: bool = False
    is_new: bool = False
    is_updated: bool = False
    is_returned: bool = False

    @property
    def kind(self) -> str:
        if self.is_new:
            return "new"
        return "returned" if self.is_returned else "updated"


def format_salary(metadata: dict[str, Any]) -> str | None:
    low, high = metadata.get("salary_from"), metadata.get("salary_to")
    if low is None and high is None:
        return None
    currency = metadata.get("salary_currency") or ""
    periods = {"hour": "/час", "year": "/год", "unit": " за единицу"}
    period = periods.get(metadata.get("salary_period") or "", "")
    if low is not None and high is not None and low != high:
        amount = f"{low:,}–{high:,}"
    elif low is not None:
        amount = f"от {low:,}" if high is None else f"{low:,}"
    else:
        amount = f"до {high:,}"
    return f"{amount} {currency}{period}".replace(",", " ").strip()


def build_snapshot(
    vacancy_id: int,
    title: str,
    *,
    url: str | None = None,
    company: str | Any = None,
    metadata: dict[str, Any] | None = None,
    published_at: datetime | None = None,
    first_seen_at: datetime | None = None,
    changed_at: datetime | None = None,
    auto_linked: bool = False,
    is_new: bool = False,
    is_updated: bool = False,
    is_returned: bool = False,
) -> NewVacancy:
    """The run's snapshot of one vacancy; the company's canonical name is resolved by the run."""
    return NewVacancy(
        id=vacancy_id,
        title=title,
        company=company if isinstance(company, str) else None,
        salary=format_salary(metadata or {}),
        url=url,
        published_at=published_at,
        first_seen_at=first_seen_at,
        changed_at=changed_at,
        auto_linked=auto_linked,
        is_new=is_new,
        is_updated=is_updated,
        is_returned=is_returned,
    )


@dataclass(frozen=True)
class RunListedVacancy:
    """A vacancy of a run's list, for the run history (spec 039 §8)."""

    vacancy_id: int | None
    title: str
    url: str | None
    company: str | None
    salary: str | None
    auto_linked: bool
    deleted: bool
    position: int


@dataclass
class RunLists:
    new: list[RunListedVacancy] = field(default_factory=list)
    updated: list[RunListedVacancy] = field(default_factory=list)
    returned: list[RunListedVacancy] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.new or self.updated or self.returned)


def _merged(events: list[NewVacancy]) -> list[NewVacancy]:
    """One snapshot per vacancy, the flags united; the first appearance keeps the position."""
    merged: dict[int, NewVacancy] = {}
    order: list[int] = []
    for event in events:
        current = merged.get(event.id)
        if current is None:
            merged[event.id] = replace(event)
            order.append(event.id)
            continue
        merged[event.id] = replace(
            event,
            is_new=current.is_new or event.is_new,
            is_updated=current.is_updated or event.is_updated,
            is_returned=current.is_returned or event.is_returned,
            auto_linked=current.auto_linked or event.auto_linked,
        )
    return [merged[vacancy_id] for vacancy_id in order]


# The run counters written with every batch of vacancies (spec 040 §3.1).
class RunCounters(Protocol):
    fetched: int
    partially_fetched: int
    matched: int
    created: int
    updated: int
    skipped: int
    hidden_language: int
    deleted_language: int


async def save_events(session: AsyncSession, run_id: int, events: list[NewVacancy]) -> None:
    """Upsert the batch's snapshots (spec 040 §3.2): one row per vacancy in the run.

    A repeated vacancy updates the same row: the snapshot is the later one, the flags are united,
    `position` keeps the first appearance. The companies get their canonical names here
    (spec 021 §4.1), once per event.
    """
    merged = _merged(events)
    if not merged:
        return
    companies = sorted({e.company for e in merged if e.company})
    refs = await registry.refs_of(session, companies) if companies else {}

    def canonical(name: str | None) -> str | None:
        ref = refs.get(name) if name is not None else None
        return ref.name if ref is not None else name

    base = await session.scalar(
        select(func.coalesce(func.max(RunVacancy.position), -1)).where(RunVacancy.run_id == run_id)
    )
    start = int(base if base is not None else -1) + 1
    rows = [
        {
            "run_id": run_id,
            "vacancy_id": event.id,
            "title": event.title,
            "url": event.url,
            "company": canonical(event.company),
            "salary": event.salary,
            "published_at": event.published_at,
            "first_seen_at": event.first_seen_at,
            "changed_at": event.changed_at,
            "is_new": event.is_new,
            "is_updated": event.is_updated,
            "is_returned": event.is_returned,
            "auto_linked": event.auto_linked,
            "position": start + position,
        }
        for position, event in enumerate(merged)
    ]
    stmt = pg_insert(RunVacancy).values(rows)
    await session.execute(
        stmt.on_conflict_do_update(
            constraint="uq_run_vacancies_run_vacancy",
            set_={
                "title": stmt.excluded.title,
                "url": stmt.excluded.url,
                "company": stmt.excluded.company,
                "salary": stmt.excluded.salary,
                "published_at": stmt.excluded.published_at,
                "first_seen_at": stmt.excluded.first_seen_at,
                "changed_at": stmt.excluded.changed_at,
                "is_new": RunVacancy.is_new | stmt.excluded.is_new,
                "is_updated": RunVacancy.is_updated | stmt.excluded.is_updated,
                "is_returned": RunVacancy.is_returned | stmt.excluded.is_returned,
                "auto_linked": RunVacancy.auto_linked | stmt.excluded.auto_linked,
            },
        )
    )


async def save_progress(
    session: AsyncSession,
    run_id: int,
    counters: RunCounters,
    events: list[NewVacancy],
) -> None:
    """Fix the counters and the lists in the transaction of the batch (spec 040 §3.1).

    `progress_at` moves with them: a run that keeps saving results is alive (spec 040 §5.3).
    """
    await session.execute(
        update(Run)
        .where(Run.id == run_id)
        .values(
            progress_at=datetime.now(UTC),
            fetched=counters.fetched,
            partially_fetched=counters.partially_fetched,
            matched=counters.matched,
            created=counters.created,
            updated=counters.updated,
            skipped=counters.skipped,
            hidden_language=counters.hidden_language,
            deleted_language=counters.deleted_language,
        )
    )
    await save_events(session, run_id, events)


async def rows_for_runs(session: AsyncSession, run_ids: list[int]) -> dict[int, list[RunVacancy]]:
    """The saved snapshots by run, in the order the run saw them."""
    if not run_ids:
        return {}
    rows = await session.scalars(
        select(RunVacancy)
        .where(RunVacancy.run_id.in_(run_ids))
        .order_by(RunVacancy.run_id, RunVacancy.position)
    )
    out: dict[int, list[RunVacancy]] = {run_id: [] for run_id in run_ids}
    for row in rows:
        out[row.run_id].append(row)
    return out


def _listed(row: RunVacancy, deleted: bool) -> RunListedVacancy:
    return RunListedVacancy(
        vacancy_id=row.vacancy_id,
        title=row.title,
        url=row.url,
        company=row.company,
        salary=row.salary,
        auto_linked=row.auto_linked,
        deleted=deleted,
        position=row.position,
    )


async def run_vacancies(session: AsyncSession, run_id: int) -> RunLists | None:
    """The run's lists for the history; None for an unknown run (spec 039 §8)."""
    if await session.get(Run, run_id) is None:
        return None
    rows = (await rows_for_runs(session, [run_id])).get(run_id, [])
    ids = [row.vacancy_id for row in rows if row.vacancy_id is not None]
    existing = set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(ids))))
    lists = RunLists()
    for row in rows:
        deleted = row.vacancy_id is None or row.vacancy_id not in existing
        if row.is_new:
            lists.new.append(_listed(row, deleted))
        if row.is_updated:
            lists.updated.append(_listed(row, deleted))
        if row.is_returned:
            lists.returned.append(_listed(row, deleted))
    return lists


async def period_rows(session: AsyncSession, since: datetime, until: datetime) -> list[Run]:
    """Finished runs of the period that would notify, without one-vacancy runs (§6)."""
    return list(
        await session.scalars(
            select(Run)
            .where(
                Run.finished_at.is_not(None),
                Run.finished_at > since,
                Run.finished_at <= until,
                Run.notify.is_(True),
                ~Run.one_vacancy(),
            )
            .order_by(Run.finished_at, Run.id)
        )
    )
