"""Run snapshots (kept here for the runs modules; the data lives in `domain.run_lists`)."""

from vacancy_aggregator.domain.run_lists import NewVacancy, format_salary, snapshot

__all__ = ["NewVacancy", "format_salary", "snapshot"]
