"""Apply deadline, daily goal and stats by day (spec 014).

Days are calendar days in `settings.timezone`. The deadline and the goal keep their history by
day (§2.1), so changing a setting does not rewrite past days.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, delete, distinct, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.db.models import (
    Application,
    SettingHistory,
    Vacancy,
    VacancyGroup,
    VacancyRevision,
)
from vacancy_aggregator.domain import publications

DEADLINE = "deadline_days"
GOAL = "daily_goal"

History = list[tuple[date, int]]
"""(first day, value), sorted by day; the first item starts at `date.min`."""


def today(settings: Settings) -> date:
    return datetime.now(settings.zone).date()


def _current(settings: Settings) -> dict[str, int]:
    return {
        DEADLINE: settings.applications.deadline_days,
        GOAL: settings.applications.daily_goal,
    }


def value_on(history: History, day: date) -> int | None:
    """The value in effect on `day`: the latest change not after it."""
    value = None
    for start, v in history:
        if start > day:
            break
        value = v
    return value


def last_day(published: date, history: History) -> date:
    """The last day to apply with the deadline's history (spec 014 §5.1): the first day D ≥ P with
    P + deadline(D) ≤ D. Within a stretch [s, next) of one value w the earliest such D is
    max(P, s, P + w), if it is still before the next change."""
    for i, (start, days) in enumerate(history):
        candidate = max(published, start, published + timedelta(days=days))
        if i + 1 == len(history) or candidate < history[i + 1][0]:
            return candidate
    raise ValueError("empty history")


async def load_history(session: AsyncSession) -> dict[str, History]:
    rows = await session.execute(
        select(SettingHistory.key, SettingHistory.day, SettingHistory.value).order_by(
            SettingHistory.key, SettingHistory.day
        )
    )
    history: dict[str, History] = defaultdict(list)
    for key, day, value in rows:
        history[key].append((day, value))
    return history


async def record_history(
    session: AsyncSession, settings: Settings, day: date | None = None
) -> dict[str, History]:
    """Write the current values if they differ from the last recorded ones (§2.1): the first
    record starts at `date.min`, a change — at `day` (today); one row per key and day."""
    day = day or today(settings)
    history = await load_history(session)
    changed = False
    for key, value in _current(settings).items():
        past = history.get(key)
        if past and past[-1][1] == value:
            continue
        start = day if past else date.min
        stmt = insert(SettingHistory).values(key=key, day=start, value=value)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[SettingHistory.key, SettingHistory.day], set_={"value": value}
            )
        )
        changed = True
    return await load_history(session) if changed else history


async def rewrite_deadline_history(session: AsyncSession, settings: Settings) -> None:
    """Past days as if the current deadline had always been in effect (§2.1)."""
    await session.execute(delete(SettingHistory).where(SettingHistory.key == DEADLINE))
    await session.execute(
        insert(SettingHistory).values(
            key=DEADLINE, day=date.min, value=settings.applications.deadline_days
        )
    )


def _bounds(settings: Settings, start: date, end: date) -> tuple[datetime, datetime]:
    """[start 00:00, end + 1 00:00) in the settings' time zone."""
    zone = settings.zone
    return (
        datetime.combine(start, time.min, tzinfo=zone),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone),
    )


def _local_day(settings: Settings, column: Any) -> Any:
    return func.date(func.timezone(settings.timezone, column))


async def expired_positions(
    session: AsyncSession,
    settings: Settings,
    start: date,
    end: date,
    history: History | None = None,
) -> dict[date, set[int]]:
    """Positions whose last day (with the deadline's history) is in [start, end] and that had no
    application by the end of it (§5.1); hidden positions and closed vacancies are left out."""
    if history is None:
        history = (await record_history(session, settings))[DEADLINE]
    longest = max(days for _, days in history)
    # A vacancy's last day is at most P + longest: earlier publications cannot reach `start`.
    since, _ = _bounds(settings, start - timedelta(days=longest + 1), start)
    # Spec 048 §4.4: the deadline counts from the position's last publication — a republication
    # in another source renews it; the discovery date only when the position has no date at all.
    published = publications.last_published()
    rows = await session.execute(
        select(Vacancy.group_id, _local_day(settings, published))
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(VacancyGroup.hidden.is_(False), Vacancy.is_archived.is_(False), published >= since)
    )
    last: dict[int, date] = {}
    for group_id, day in rows:
        d = last_day(day, history)
        if d > last.get(group_id, date.min):
            last[group_id] = d
    last = {g: d for g, d in last.items() if start <= d <= end}
    if not last:
        return {}
    applied: dict[int, date] = dict(
        (
            await session.execute(
                select(Vacancy.group_id, func.min(_local_day(settings, Application.applied_at)))
                .join(Vacancy, Vacancy.id == Application.vacancy_id)
                .where(Vacancy.group_id.in_(last))
                .group_by(Vacancy.group_id)
            )
        ).all()
    )
    by_day: dict[date, set[int]] = defaultdict(set)
    for group_id, d in last.items():
        applied_on = applied.get(group_id)
        if applied_on is None or applied_on > d:
            by_day[d].add(group_id)
    return by_day


@dataclass
class DayStats:
    day: date
    new: int
    applications: int
    goal: int | None
    hidden: int
    expired: int
    edited: int = 0  # positions the employer edited (spec 028 §4.3)


async def _count_by_day(
    session: AsyncSession,
    settings: Settings,
    column: Any,
    start: date,
    end: date,
    source: Any,
    *where: Any,
) -> dict[date, int]:
    since, until = _bounds(settings, start, end)
    day = _local_day(settings, column)
    rows = await session.execute(
        select(day, func.count())
        .select_from(source)
        .where(and_(column >= since, column < until), *where)
        .group_by(day)
    )
    return dict(rows.all())


async def _edited_by_day(
    session: AsyncSession, settings: Settings, start: date, end: date
) -> dict[date, int]:
    """Positions with an employer's edit by day (spec 028 §4.3): one per position and day."""
    since, until = _bounds(settings, start, end)
    day = _local_day(settings, VacancyRevision.changed_at)
    rows = await session.execute(
        select(day, func.count(distinct(Vacancy.group_id)))
        .join(Vacancy, Vacancy.id == VacancyRevision.vacancy_id)
        .where(
            VacancyRevision.edited,
            VacancyRevision.changed_at >= since,
            VacancyRevision.changed_at < until,
        )
        .group_by(day)
    )
    return dict(rows.tuples().all())


async def daily_stats(
    session: AsyncSession, settings: Settings, start: date, end: date
) -> list[DayStats]:
    """Rows from `end` back to `start` (§5): new positions, applications, the goal of the day,
    positions hidden that day, positions expired without an application."""
    history = await record_history(session, settings)
    # A position is new on the day its first vacancy was collected.
    firsts = (
        select(func.min(Vacancy.first_seen_at).label("first_seen_at"))
        .group_by(Vacancy.group_id)
        .subquery()
    )
    new = await _count_by_day(session, settings, firsts.c.first_seen_at, start, end, firsts)
    applications = await _count_by_day(
        session, settings, Application.applied_at, start, end, Application
    )
    # Still hidden positions by the day they were hidden; unhiding drops them (§5). Hidden by the
    # collector for the language are not the user's doing (spec 030 §7).
    hidden = await _count_by_day(
        session,
        settings,
        VacancyGroup.hidden_at,
        start,
        end,
        VacancyGroup,
        VacancyGroup.hidden_auto.is_(False),
    )
    expired = await expired_positions(session, settings, start, end, history[DEADLINE])
    edited = await _edited_by_day(session, settings, start, end)
    days = []
    day = end
    while day >= start:
        goal = value_on(history[GOAL], day)
        days.append(
            DayStats(
                day=day,
                new=new.get(day, 0),
                applications=applications.get(day, 0),
                goal=goal or None,
                hidden=hidden.get(day, 0),
                expired=len(expired.get(day, ())),
                edited=edited.get(day, 0),
            )
        )
        day -= timedelta(days=1)
    return days
