"""Spec 039 §4.4, §5.2, §6: the prepared notification context."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_pipeline import FakeConnector, item

from vacancy_aggregator.config import EnvSettings, Settings, parse_config
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import deletion, groups, notification_context, saved_filters
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db


def settings_for(
    filter_id: int | None = None, *, all_max: int = 10, max_items: int = 10
) -> Settings:
    sets = (
        f"  sets: [{{id: {filter_id}, max_items: {max_items}}}]\n" if filter_id else "  sets: []\n"
    )
    return parse_config(
        "keywords: [python]\n"
        "notifications:\n"
        "  enabled: true\n"
        "  chat_id: 1\n"
        f"  all_max_items: {all_max}\n"
        f"{sets}"
        "sources: [{id: fake, platform: talanto}]\n",
        Path("settings.yaml"),
    ).settings


async def collect(db, settings: Settings, *items) -> list:
    return await run_source(
        "fake",
        settings,
        env=EnvSettings(),
        sessionmaker=db,
        connector_factory=lambda _: FakeConnector(list(items)),
    )


async def context(db, settings: Settings, result):
    async with db() as session:
        return await notification_context.build_run_context(session, settings, [result])


async def test_new_vacancies_are_grouped_by_the_saved_sets(db) -> None:
    async with db.begin() as session:
        backend = await saved_filters.create(session, "Backend", "skills=Backend")
    settings = settings_for(backend.id)
    result = await collect(
        db,
        settings,
        item("1", "Python backend", "", skills=[{"name": "Python"}, {"name": "Backend"}]),
        item("2", "Python dev", "", skills=[{"name": "Python"}]),
    )

    ctx = await context(db, settings, result)

    assert ctx.kind == "run" and ctx.period_start is None
    assert [block.name for block in ctx.new_sets] == ["Backend", "Все"]
    assert [v.title for v in ctx.new_sets[0].items] == ["Python backend"]
    # The earlier set's vacancy is not repeated (dedupe_sets), its count stays.
    assert [v.title for v in ctx.new_sets[1].items] == ["Python dev"]
    assert ctx.new_sets[1].count == 2
    assert ctx.totals.new == 2 and not ctx.not_in_sets
    assert all(v.kind == "new" and v.reason == "none" for v in ctx.new_sets[1].items)
    assert ctx.updated == [] and ctx.returned == []


async def test_a_vacancy_outside_the_sets_has_a_reason(db) -> None:
    async with db.begin() as session:
        backend = await saved_filters.create(session, "Backend", "skills=Backend")
    settings = settings_for(backend.id, all_max=0)
    result = await collect(
        db,
        settings,
        item("1", "Python backend", "", skills=[{"name": "Backend"}]),
        item("2", "Python dev", ""),
    )

    ctx = await context(db, settings, result)

    assert [block.name for block in ctx.new_sets] == ["Backend"]
    assert [(v.title, v.reason) for v in ctx.not_in_sets] == [("Python dev", "filtered")]
    assert ctx.totals.not_in_sets == 1


async def test_a_hidden_position_is_not_in_the_sets(db) -> None:
    async with db.begin() as session:
        backend = await saved_filters.create(session, "Backend", "skills=Backend")
    settings = settings_for(backend.id)
    result = await collect(
        db,
        settings,
        item("1", "Python backend", "", skills=[{"name": "Backend"}]),
        item("2", "Python dev", ""),
    )
    async with db.begin() as session:
        vacancy = await session.scalar(select(Vacancy).where(Vacancy.external_id == "2"))
        assert vacancy is not None
        await groups.share(session, vacancy, hidden=True)
        await groups.refresh_of(session, vacancy.id)

    ctx = await context(db, settings, result)
    assert [(v.title, v.reason) for v in ctx.not_in_sets] == [("Python dev", "hidden")]


async def test_a_linked_new_vacancy_is_not_in_the_sets(db) -> None:
    async with db.begin() as session:
        backend = await saved_filters.create(session, "Backend", "skills=Backend")
    settings = settings_for(backend.id)
    result = await collect(
        db,
        settings,
        item("1", "Python backend", "", skills=[{"name": "Backend"}]),
        item("2", "Python dev", ""),
    )
    async with db.begin() as session:
        first = await session.scalar(select(Vacancy).where(Vacancy.external_id == "1"))
        second = await session.scalar(select(Vacancy).where(Vacancy.external_id == "2"))
        assert first is not None and second is not None
        group = await groups.link(session, first.id, second.id)
        await groups.set_canonical(session, group.id, first.id)

    ctx = await context(db, settings, result)
    assert [(v.title, v.reason) for v in ctx.not_in_sets] == [("Python dev", "linked")]
    assert ctx.not_in_sets[0].vacancy_id == result.new[1].id


async def test_a_deleted_new_vacancy_stays_in_history_and_leaves_the_sets(db) -> None:
    async with db.begin() as session:
        backend = await saved_filters.create(session, "Backend", "skills=Backend")
    settings = settings_for(backend.id)
    result = await collect(
        db,
        settings,
        item("1", "Python backend", "", skills=[{"name": "Backend"}]),
        item("2", "Python dev", ""),
    )
    async with db.begin() as session:
        vacancy = await session.scalar(select(Vacancy).where(Vacancy.external_id == "2"))
        assert vacancy is not None
        await deletion.delete_vacancies(session, [vacancy.id], exclude=False)

    ctx = await context(db, settings, result)
    assert [(v.title, v.reason, v.vacancy_id) for v in ctx.not_in_sets] == [
        ("Python dev", "deleted", None)
    ]
    assert ctx.totals.new == 2 and ctx.totals.not_in_sets == 1


async def test_updated_and_returned_are_flat_lists_whatever_the_visibility(db) -> None:
    settings = settings_for()
    await collect(db, settings, item("1", "Python dev", ""))
    result = await collect(db, settings, item("1", "Python dev v2", ""))
    async with db.begin() as session:
        vacancy = await session.scalar(select(Vacancy))
        assert vacancy is not None
        await groups.share(session, vacancy, hidden=True)
        await groups.refresh_of(session, vacancy.id)

    ctx = await context(db, settings, result)
    assert [v.title for v in ctx.updated] == ["Python dev v2"]
    assert ctx.updated[0].kind == "updated" and ctx.updated[0].vacancy_id is not None
    assert ctx.totals.updated == 1


async def test_no_enabled_sets_means_no_message_from_new_vacancies(db) -> None:
    settings = settings_for(all_max=0)
    result = await collect(db, settings, item("1", "Python dev", ""))

    ctx = await context(db, settings, result)

    assert ctx.new_sets == [] and ctx.not_in_sets == []
    assert ctx.totals.new == 1


async def test_the_digest_covers_the_runs_of_the_period(db) -> None:
    settings = settings_for()
    first = await collect(db, settings, item("1", "Python dev", ""))
    second = await collect(db, settings, item("2", "Python backend", ""))
    until = datetime.now(UTC) + timedelta(minutes=1)

    async with db() as session:
        ctx = await notification_context.build_digest_context(
            session, settings, until - timedelta(hours=1), until
        )

    assert ctx.kind == "digest" and ctx.period_start is not None
    assert [run.id for run in ctx.runs] == [first.run_id, second.run_id]
    assert {v.title for v in ctx.new_sets[0].items} == {"Python dev", "Python backend"}
    assert ctx.totals.new == 2

    async with db() as session:
        empty = await notification_context.build_digest_context(
            session, settings, until, until + timedelta(hours=1)
        )
    assert empty.runs == [] and empty.totals.new == 0


async def test_a_one_vacancy_run_is_not_in_the_digest(db) -> None:
    settings = settings_for()
    await collect(db, settings, item("1", "Python dev", ""))
    async with db.begin() as session:
        from vacancy_aggregator.db.models import Run

        run = await session.scalar(select(Run))
        assert run is not None
        run.notify = False
    until = datetime.now(UTC) + timedelta(minutes=1)
    async with db() as session:
        ctx = await notification_context.build_digest_context(
            session, settings, until - timedelta(hours=1), until
        )
    assert ctx.runs == []
