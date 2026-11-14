"""Spec 028 §3.6: the edit window of web sources — known vacancies opened again in a run."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from vacancy_aggregator.config import ConfigError, EnvSettings, parse_config
from vacancy_aggregator.config.models import parse_window
from vacancy_aggregator.connectors import hh
from vacancy_aggregator.connectors.base import Connector, NormalizedVacancy, RunContext, Visit
from vacancy_aggregator.connectors.web_inputs import web_inputs
from vacancy_aggregator.db.models import Exclusion, Vacancy, VacancyGroup, VacancyInput
from vacancy_aggregator.domain import revisions
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db

VID = "138858145"
PAGE = (Path(__file__).parent / "fixtures" / "hh" / f"vacancy-{VID}.html").read_text()


def settings(window: str = "3d"):
    return parse_config(
        "keywords: [python]\nsources: [{id: hh, platform: hh, schedule: 2h,"
        f" edit_window: '{window}', recheck_interval: 1d}}]",
        Path("s.yaml"),
    ).settings


class Search(Connector):
    """A search page with one card, the vacancy page behind it — a run's loop in short."""

    platform = "hh"

    def __init__(self, salary: str = "400", title: str = "Senior Python Backend-разработчик"):
        self.salary, self.title, self.visits, self.opened = salary, title, [], 0

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        card = hh.Card(VID, self.title)
        visit = await ctx.visit(VID, card.title, None)
        self.visits.append(visit)
        if visit in (Visit.NEW, Visit.RECHECK):
            self.opened += 1
            html = PAGE.replace("400&nbsp;000", f"{self.salary}&nbsp;000")
            item = hh.from_inputs(web_inputs("hh", VID, html, card))
            assert item is not None
            # The fixture page is old: keep it in max_age and in the window, as a fresh one.
            item.published_at = datetime.now(UTC) - timedelta(hours=5)
            yield item


async def run(db, connector: Search, window: str = "3d") -> None:
    result = await run_source(
        "hh", settings(window), env=EnvSettings(), sessionmaker=db,
        connector_factory=lambda _: connector,
    )  # fmt: skip
    assert result.status == "success", result.error


async def vacancy_id(db) -> int:
    async with db() as s:
        return await s.scalar(Vacancy.__table__.select().with_only_columns(Vacancy.id))


async def age_inputs(db, by: timedelta) -> None:
    async with db.begin() as s:
        await s.execute(update(VacancyInput).values(fetched_at=VacancyInput.fetched_at - by))


async def test_window_opens_known_vacancies_once_per_interval(db) -> None:
    await run(db, first := Search())
    assert first.visits == [Visit.NEW]
    async with db() as s:
        vid = await vacancy_id(db)
        assert (await s.get_one(VacancyInput, vid)).card_title == first.title

    await run(db, again := Search(salary="450"))
    assert again.visits == [Visit.WINDOW] and again.opened == 0  # opened less than a day ago

    await age_inputs(db, timedelta(days=2))
    await run(db, later := Search(salary="450"))
    assert later.visits == [Visit.RECHECK] and later.opened == 1
    async with db() as s:
        (rev,) = await revisions.list_revisions(s, vid)
    assert rev.kind == "collect" and rev.changes["meta.salary_from"]["new"] == 450000


async def test_a_renamed_card_is_due_at_once(db) -> None:
    await run(db, Search())
    await run(db, renamed := Search(title="Python Backend-разработчик"))
    assert renamed.visits == [Visit.RECHECK]


async def test_no_window_and_hidden_positions(db) -> None:
    await run(db, Search(), window="0")
    await age_inputs(db, timedelta(days=2))
    await run(db, off := Search(), window="0")
    assert off.visits == [Visit.KNOWN]  # as before spec 028
    async with db.begin() as s:
        await s.execute(update(VacancyGroup).values(hidden=True))
    await run(db, hidden := Search())
    assert hidden.visits == [Visit.WINDOW]


async def test_out_of_the_window_and_excluded(db) -> None:
    await run(db, Search())
    async with db.begin() as s:
        week_ago = datetime.now(UTC) - timedelta(days=7)
        await s.execute(update(Vacancy).values(published_at=week_ago))
    await age_inputs(db, timedelta(days=2))
    await run(db, old := Search())
    assert old.visits == [Visit.KNOWN]
    async with db.begin() as s:
        s.add(Exclusion(source_id="hh", external_id="other", title="Other"))
    async with db() as s:
        now = datetime.now(UTC)
        found = await revisions.visit(
            s, "hh", "other", None, None, window=timedelta(days=3),
            interval=timedelta(days=1), now=now,
        )  # fmt: skip
    assert found is Visit.KNOWN


def test_window_zero_and_durations() -> None:
    assert parse_window("0") == timedelta(0) and parse_window("3d") == timedelta(days=3)
    with pytest.raises(ValueError):
        parse_window("-1d")
    with pytest.raises(ConfigError):
        settings("soon")
