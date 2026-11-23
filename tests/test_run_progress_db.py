"""Spec 040 §3: the run's counters and lists are fixed with every batch of vacancies."""

import asyncio

import pytest
from sqlalchemy import select
from test_pipeline import FakeConnector, item, run

from vacancy_aggregator.db.models import Run, RunVacancy

pytestmark = pytest.mark.db


async def test_progress_is_visible_while_the_run_is_active(db) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    class Slow(FakeConnector):
        async def fetch(self, ctx):
            for vacancy in self.items:
                yield vacancy
            started.set()
            await release.wait()

    vacancy_items = [item(str(n), f"Python dev {n}") for n in range(20)]
    task = asyncio.create_task(run(db, Slow(vacancy_items)))
    await started.wait()
    async with db() as session:
        current = await session.scalar(select(Run).where(Run.status == "running"))
        rows = list(await session.scalars(select(RunVacancy)))
    assert current is not None
    assert (current.fetched, current.created) == (20, 20)
    assert len(rows) == 20
    release.set()
    assert (await task).status == "success"


async def test_a_repeated_vacancy_updates_the_same_row(db) -> None:
    # The same vacancy twice: new in the first batch, updated in the second one (spec 040 §3.2).
    items = [item(str(n), f"Python dev {n}") for n in range(1, 21)]
    items.append(item("1", "Python dev renamed", company="Acme"))
    result = await run(db, FakeConnector(items))
    assert (result.created, result.updated) == (20, 1)
    async with db() as session:
        rows = list(
            await session.scalars(
                select(RunVacancy)
                .where(RunVacancy.run_id == result.run_id)
                .order_by(RunVacancy.position)
            )
        )
    assert len(rows) == 20  # one row per vacancy, not per event
    first = rows[0]
    assert first.is_new and first.is_updated and not first.is_returned
    assert first.title == "Python dev renamed" and first.company == "Acme"
    assert first.position == 0  # the first appearance keeps the position
    assert [row.position for row in rows] == list(range(20))
