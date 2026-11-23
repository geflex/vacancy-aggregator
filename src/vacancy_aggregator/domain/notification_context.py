"""The prepared context of a notification message (spec 039 §5.2).

No database access at render time: everything the template may use is collected here. Filter
sets and skill scores are computed live from the saved `vacancy_id`s; the run's lists keep the
snapshot it saw (spec 039 §4).
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from markupsafe import Markup, escape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config import Settings
from vacancy_aggregator.db.models import Run, RunVacancy, Vacancy, VacancyGroup
from vacancy_aggregator.domain import notification_sets, run_lists


@dataclass(frozen=True)
class NotificationVacancy:
    """A vacancy of the context (spec 039 §5.2); `link` is safe HTML, `score` only in sets."""

    vacancy_id: int | None
    kind: str
    title: str
    url: str | None
    company: str | None
    salary: str | None
    source_id: str
    source_name: str
    auto_linked: bool
    reason: str
    published_at: datetime | None
    first_seen_at: datetime | None
    changed_at: datetime | None
    position: int
    score: int | None = None

    @property
    def link(self) -> Markup:
        title = escape(self.title)
        if self.url:
            return Markup(f'<a href="{escape(self.url)}">{title}</a>')
        return Markup(title)

    @property
    def line(self) -> Markup:
        """The compact list line: percent, link, company and salary (spec 039 §5.6)."""
        text = Markup(f"{self.score}% — ") if self.score is not None else Markup()
        text += self.link
        extra = " — ".join(str(x) for x in (self.company, self.salary) if x)
        return text + (Markup(" — ") + escape(extra) if extra else Markup())


@dataclass(frozen=True)
class SetBlock:
    id: int | None
    name: str
    count: int
    available: int
    max_items: int
    items: list[NotificationVacancy] = field(default_factory=list)


@dataclass(frozen=True)
class RunInfo:
    id: int
    source_id: str
    source_name: str
    status: str
    trigger: str
    created: int
    updated: int
    returned: int
    auto_linked: int
    hidden_language: int
    deleted_language: int
    error: str | None
    finished_at: datetime | None

    @property
    def icon(self) -> str:
        return {
            "success": "✅",
            "partial": "⚠️",
            "failed": "❌",
            "busy": "⏳",
        }.get(self.status, "•")


@dataclass
class Totals:
    new: int = 0
    updated: int = 0
    returned: int = 0
    auto_linked: int = 0
    hidden_language: int = 0
    deleted_language: int = 0
    not_in_sets: int = 0


@dataclass
class NotificationContext:
    kind: str
    runs: list[RunInfo] = field(default_factory=list)
    new_sets: list[SetBlock] = field(default_factory=list)
    updated: list[NotificationVacancy] = field(default_factory=list)
    returned: list[NotificationVacancy] = field(default_factory=list)
    not_in_sets: list[NotificationVacancy] = field(default_factory=list)
    totals: Totals = field(default_factory=Totals)
    warnings: list[RunInfo] = field(default_factory=list)
    errors: list[RunInfo] = field(default_factory=list)
    period_start: datetime | None = None
    period_end: datetime | None = None
    now: datetime | None = None


@dataclass
class _Event:
    """The merged snapshot of one vacancy over the runs of the message."""

    vacancy_id: int | None
    title: str
    url: str | None
    company: str | None
    salary: str | None
    source_id: str
    source_name: str
    auto_linked: bool
    published_at: datetime | None
    first_seen_at: datetime | None
    changed_at: datetime | None
    position: int
    is_new: bool
    is_updated: bool
    is_returned: bool


def _run_info(run: Run, source_name: str, rows: list[RunVacancy]) -> RunInfo:
    return RunInfo(
        id=run.id,
        source_id=run.source_id,
        source_name=source_name,
        status=run.status,
        trigger=run.trigger,
        created=run.created,
        updated=run.updated,
        returned=sum(1 for row in rows if row.is_returned),
        auto_linked=sum(1 for row in rows if row.is_new and row.auto_linked),
        hidden_language=run.hidden_language,
        deleted_language=run.deleted_language,
        error=run.error,
        finished_at=run.finished_at,
    )


def _source_name(settings: Settings, source_id: str) -> str:
    try:
        source = settings.source(source_id)
    except KeyError:
        return source_id
    return source.name or source_id


def _merge(rows: list[RunVacancy], names: dict[int, tuple[str, str]]) -> list[_Event]:
    """One event per vacancy; `new` wins over `returned`, `returned` over `updated` (§5.4)."""
    merged: dict[Any, _Event] = {}
    order: list[Any] = []
    for row in rows:
        source_id, source_name = names.get(row.run_id, ("", ""))
        key: Any = row.vacancy_id if row.vacancy_id is not None else ("row", row.id)
        current = merged.get(key)
        if current is None:
            merged[key] = _Event(
                vacancy_id=row.vacancy_id,
                title=row.title,
                url=row.url,
                company=row.company,
                salary=row.salary,
                source_id=source_id,
                source_name=source_name,
                auto_linked=row.auto_linked,
                published_at=row.published_at,
                first_seen_at=row.first_seen_at,
                changed_at=row.changed_at,
                position=row.position,
                is_new=row.is_new,
                is_updated=row.is_updated,
                is_returned=row.is_returned,
            )
            order.append(key)
            continue
        # The snapshot follows the kind that wins the display; the flags are always united.
        take = (
            row.is_new
            or (not current.is_new and row.is_returned and not current.is_returned)
            or (not current.is_new and not current.is_returned and not row.is_returned)
        )
        if take:
            current.title, current.url, current.company = row.title, row.url, row.company
            current.salary, current.published_at = row.salary, row.published_at
            current.first_seen_at, current.changed_at = row.first_seen_at, row.changed_at
        current.is_new = current.is_new or row.is_new
        current.is_updated = current.is_updated or row.is_updated
        current.is_returned = current.is_returned or row.is_returned
        current.auto_linked = current.auto_linked or row.auto_linked
    return [merged[key] for key in order]


def _vacancy(event: _Event, kind: str, reason: str = "none", score: int | None = None):
    return NotificationVacancy(
        vacancy_id=event.vacancy_id,
        kind=kind,
        title=event.title,
        url=event.url,
        company=event.company,
        salary=event.salary,
        source_id=event.source_id,
        source_name=event.source_name,
        auto_linked=event.auto_linked,
        reason=reason,
        published_at=event.published_at,
        first_seen_at=event.first_seen_at,
        changed_at=event.changed_at,
        position=event.position,
        score=score,
    )


async def _reasons(session: AsyncSession, vacancy_ids: list[int]) -> dict[int, str]:
    """Why a new vacancy is not in the set blocks (spec 039 §4.4)."""
    if not vacancy_ids:
        return {}
    rows = (
        await session.execute(
            select(Vacancy.id, VacancyGroup.hidden, VacancyGroup.canonical_vacancy_id)
            .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
            .where(Vacancy.id.in_(vacancy_ids))
        )
    ).all()
    out: dict[int, str] = {}
    for row in rows:
        if row.hidden:
            out[row.id] = "hidden"
        elif row.canonical_vacancy_id is not None and row.canonical_vacancy_id != row.id:
            out[row.id] = "linked"
        else:
            out[row.id] = "filtered"
    for vacancy_id in vacancy_ids:
        out.setdefault(vacancy_id, "deleted")
    return out


async def _context(
    session: AsyncSession,
    settings: Settings,
    *,
    kind: str,
    runs: list[RunInfo],
    rows: list[RunVacancy],
    names: dict[int, tuple[str, str]],
    totals: Totals,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
) -> NotificationContext:
    events = _merge(rows, names)
    new_events = [event for event in events if event.is_new]
    returned_events = [event for event in events if not event.is_new and event.is_returned]
    updated_events = [
        event for event in events if not event.is_new and not event.is_returned and event.is_updated
    ]

    totals.new = sum(1 for event in new_events)
    totals.updated = sum(1 for row in rows if row.is_updated)
    totals.returned = sum(1 for row in rows if row.is_returned)
    totals.auto_linked = sum(1 for event in new_events if event.auto_linked)
    totals.hidden_language = sum(run.hidden_language for run in runs)
    totals.deleted_language = sum(run.deleted_language for run in runs)
    new_ids = [event.vacancy_id for event in new_events if event.vacancy_id is not None]
    summaries = await notification_sets.set_summaries(session, settings, new_ids)
    by_id = {event.vacancy_id: event for event in new_events if event.vacancy_id is not None}

    blocks: list[SetBlock] = []
    shown: set[int] = set()
    for summary in summaries:
        items = [
            _vacancy(by_id[item.vacancy_id], "new", score=item.score)
            for item in summary.items
            if item.vacancy_id in by_id
        ]
        shown.update(item.vacancy_id for item in summary.items)
        blocks.append(
            SetBlock(
                id=summary.id,
                name=summary.name,
                count=summary.count,
                available=summary.available,
                max_items=summary.max_items,
                items=items,
            )
        )

    not_in_sets = []
    if summaries:
        missing = [event for event in new_events if event.vacancy_id not in shown]
        reasons = await _reasons(
            session, [event.vacancy_id for event in missing if event.vacancy_id is not None]
        )
        for event in missing:
            reason = "deleted" if event.vacancy_id is None else reasons[event.vacancy_id]
            not_in_sets.append(_vacancy(event, "new", reason=reason))
        totals.not_in_sets = len(not_in_sets)

    return NotificationContext(
        kind=kind,
        runs=runs,
        new_sets=blocks,
        updated=[_vacancy(event, "updated") for event in updated_events],
        returned=[_vacancy(event, "returned") for event in returned_events],
        not_in_sets=not_in_sets,
        totals=totals,
        warnings=[run for run in runs if run.status in ("partial", "busy")],
        errors=[run for run in runs if run.status == "failed"],
        period_start=period_start,
        period_end=period_end,
        now=datetime.now(UTC),
    )


def _result_info(result: Any) -> RunInfo:
    return RunInfo(
        id=result.run_id,
        source_id=result.source_id,
        source_name=result.source_name,
        status=result.status,
        trigger=result.trigger,
        created=result.created,
        updated=result.updated,
        returned=result.returned,
        auto_linked=result.auto_linked,
        hidden_language=result.hidden_language,
        deleted_language=result.deleted_language,
        error=result.error,
        finished_at=None,
    )


async def build_batch_context(
    session: AsyncSession,
    settings: Settings,
    runs: list[Run],
    *,
    extra: list[Any] | None = None,
) -> NotificationContext:
    """The message of a batch: runs and lists from the database (spec 040 §4.1).

    `extra` carries results that have no row (a source skipped as `busy`): they add a status line
    but no vacancies.
    """
    rows_by_run = await run_lists.rows_for_runs(session, [run.id for run in runs])
    infos = [_db_run_info(settings, run, rows_by_run.get(run.id, [])) for run in runs] + [
        _result_info(result) for result in extra or []
    ]
    names = {run.id: (run.source_id, _source_name(settings, run.source_id)) for run in runs}
    rows = [row for run in runs for row in rows_by_run.get(run.id, [])]
    return await _context(
        session,
        settings,
        kind="run",
        runs=infos,
        rows=rows,
        names=names,
        totals=Totals(),
    )


async def build_run_context(
    session: AsyncSession, settings: Settings, results: list[Any]
) -> NotificationContext:
    """The message of a batch from in-memory results: saved runs and lists (spec 040 §4.1)."""
    ids = [result.run_id for result in results if result.run_id > 0]
    runs = (
        list(await session.scalars(select(Run).where(Run.id.in_(ids)).order_by(Run.id)))
        if ids
        else []
    )
    found = {run.id for run in runs}
    extra = [result for result in results if result.run_id not in found]
    return await build_batch_context(session, settings, runs, extra=extra)


def _db_run_info(settings: Settings, run: Run, rows: list[RunVacancy]) -> RunInfo:
    return _run_info(run, _source_name(settings, run.source_id), rows)


async def build_single_run_context(
    session: AsyncSession, settings: Settings, run_id: int
) -> NotificationContext | None:
    """One saved run for the preview (spec 039 §8); None for an unknown run."""
    run = await session.get(Run, run_id)
    if run is None:
        return None
    rows_by_run = await run_lists.rows_for_runs(session, [run_id])
    rows = rows_by_run.get(run_id, [])
    names = {run_id: (run.source_id, _source_name(settings, run.source_id))}
    return await _context(
        session,
        settings,
        kind="run",
        runs=[_db_run_info(settings, run, rows)],
        rows=rows,
        names=names,
        totals=Totals(),
    )


async def build_digest_context(
    session: AsyncSession, settings: Settings, since: datetime, until: datetime
) -> NotificationContext:
    """Everything that happened between the last send and now (spec 039 §6)."""
    runs = await run_lists.period_rows(session, since, until)
    rows_by_run = await run_lists.rows_for_runs(session, [run.id for run in runs])
    infos = [_db_run_info(settings, run, rows_by_run.get(run.id, [])) for run in runs]
    names = {run.id: (run.source_id, _source_name(settings, run.source_id)) for run in runs}
    rows = [row for run in runs for row in rows_by_run.get(run.id, [])]
    return await _context(
        session,
        settings,
        kind="digest",
        runs=infos,
        rows=rows,
        names=names,
        totals=Totals(),
        period_start=since,
        period_end=until,
    )
