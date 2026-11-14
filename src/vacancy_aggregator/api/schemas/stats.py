"""The header's progress and stats by day (spec 014)."""

from datetime import date

from pydantic import BaseModel


class TodayStats(BaseModel):
    """The header's progress and the deadline policy for the feed and the card (spec 014 §6)."""

    day: date
    applications: int
    goal: int | None  # None: no goal
    expiring: int  # positions whose last day is today, without an application yet
    deadline_days: int
    deadline_warn_days: int
    timezone: str


class DayStatsOut(BaseModel):
    day: date
    new: int
    applications: int
    goal: int | None
    hidden: int
    expired: int
    edited: int  # spec 028 §4.3
