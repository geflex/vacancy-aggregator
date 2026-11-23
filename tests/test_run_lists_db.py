"""Spec 039 §4: the lists a run stores, their snapshots and the history."""

import pytest
from sqlalchemy import select
from test_pipeline import FakeConnector, item, run

from vacancy_aggregator.db.models import RunVacancy
from vacancy_aggregator.domain import deletion, run_lists

pytestmark = pytest.mark.db


async def test_new_vacancies_are_saved_with_their_snapshot(db) -> None:
    connector = FakeConnector(
        [
            item("1", "Python dev", "", company="Acme", salary_from=1000, salary_to=2000,
                 salary_currency="USD"),
            item("2", "Data engineer", ""),
        ]
    )  # fmt: skip
    result = await run(db, connector)
    async with db() as session:
        rows = list(await session.scalars(select(RunVacancy).order_by(RunVacancy.position)))

    assert [row.title for row in rows] == ["Python dev", "Data engineer"]
    assert [row.position for row in rows] == [0, 1]
    first = rows[0]
    assert first.is_new and not first.is_updated and not first.is_returned
    assert first.company == "Acme" and first.salary == "1 000–2 000 USD"
    assert first.vacancy_id == result.new[0].id
    assert first.first_seen_at == first.changed_at
    assert first.published_at is not None and not first.auto_linked

    async with db() as session:
        lists = await run_lists.run_vacancies(session, result.run_id)
    assert lists is not None
    assert [v.title for v in lists.new] == ["Python dev", "Data engineer"]
    assert not any(v.deleted for v in lists.new)
    assert lists.updated == [] and lists.returned == []


async def test_an_update_is_saved_with_the_new_values(db) -> None:
    await run(db, FakeConnector([item("1", "Python dev", "", company="Acme")]))
    result = await run(
        db, FakeConnector([item("1", "Python dev v2", "", company="Acme Ltd", salary_from=5)])
    )
    async with db() as session:
        rows = list(
            await session.scalars(select(RunVacancy).where(RunVacancy.run_id == result.run_id))
        )
    assert len(rows) == 1
    row = rows[0]
    assert row.is_updated and not row.is_new
    assert row.title == "Python dev v2" and row.salary == "от 5"
    # The company registry resolved «Acme Ltd» to the same company: the snapshot is canonical.
    assert row.company == "Acme"


async def test_a_deleted_vacancy_keeps_its_snapshot(db) -> None:
    result = await run(db, FakeConnector([item("1", "Python dev", "")]))
    vacancy_id = result.new[0].id
    async with db.begin() as session:
        await deletion.delete_vacancies(session, [vacancy_id], exclude=False)

    async with db() as session:
        row = await session.scalar(select(RunVacancy))
        assert row is not None and row.vacancy_id is None and row.title == "Python dev"
        lists = await run_lists.run_vacancies(session, result.run_id)
    assert lists is not None
    assert lists.new[0].deleted is True and lists.new[0].vacancy_id is None


async def test_an_unknown_run_has_no_lists(db) -> None:
    async with db() as session:
        assert await run_lists.run_vacancies(session, 999_999) is None
