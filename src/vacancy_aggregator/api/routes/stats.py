"""Daily progress and stats by day (spec 014 §4–§6)."""

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep, SettingsDep
from vacancy_aggregator.api.schemas import DayStatsOut, TodayStats
from vacancy_aggregator.domain import stats

router = APIRouter(tags=["stats"])

DEFAULT_DAYS = 30
MAX_DAYS = 400  # a year, extended back to the start of a week or month (spec 014 §5)


@router.get("/stats/today", response_model=TodayStats)
async def today(session: SessionDep, settings: SettingsDep) -> TodayStats:
    day = stats.today(settings)
    (row,) = await stats.daily_stats(session, settings, day, day)
    return TodayStats(
        day=day,
        applications=row.applications,
        goal=row.goal,
        expiring=row.expired,
        deadline_days=settings.applications.deadline_days,
        deadline_warn_days=settings.applications.deadline_warn_days,
        timezone=settings.timezone,
    )


@router.get("/stats/daily", response_model=list[DayStatsOut])
async def daily(
    session: SessionDep, settings: SettingsDep, start: date | None = None, end: date | None = None
) -> list[DayStatsOut]:
    """From `end` (default: today) back to `start` (default: 30 days), newest first."""
    end = min(end or stats.today(settings), stats.today(settings))
    start = start or end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        raise HTTPException(422, "start is after end")
    if (end - start).days >= MAX_DAYS:
        raise HTTPException(422, f"at most {MAX_DAYS} days")
    rows = await stats.daily_stats(session, settings, start, end)
    return [DayStatsOut.model_validate(r, from_attributes=True) for r in rows]
