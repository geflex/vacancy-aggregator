"""Refreshing one vacancy (spec §8.3) and deleting without excluding (spec §5.4)."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors.base import (
    Connector,
    GoneError,
    NormalizedVacancy,
    UnavailableError,
)
from vacancy_aggregator.db.models import Exclusion, Run, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.deletion import delete_vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy
from vacancy_aggregator.scheduler.worker import Worker

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    "keywords: [python]\nsources: [{id: rvc, platform: rvc, schedule: 2h}]", Path("s.yaml")
).settings


class FakeConnector(Connector):
    platform = "rvc"

    def __init__(self, result: NormalizedVacancy | None) -> None:
        self.result, self.asked = result, []

    async def fetch(self, ctx):  # pragma: no cover - not used
        yield

    async def fetch_one(self, ctx, vacancy):
        self.asked.append(vacancy)
        return self.result


async def _vacancy(db) -> int:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        item = NormalizedVacancy(
            external_id="42", title="Old title", url="https://x/42", metadata={"company": "A"}
        )
        result = await upsert_vacancy(s, "rvc", item)
        vacancy = await s.get_one(Vacancy, result.vacancy_id)
        vacancy.manual_metadata = {"company": "Mine"}
        position_sync.touch(s, vacancy)
        await position_sync.apply(s)
        return result.vacancy_id


async def _refresh(db, vacancy_id: int, connector: FakeConnector) -> Run:
    async with db.begin() as s:
        run = await enqueue_refresh(s, await s.get_one(Vacancy, vacancy_id), SETTINGS)
        again = await enqueue_refresh(s, await s.get_one(Vacancy, vacancy_id), SETTINGS)
        assert again.id == run.id  # one active refresh per vacancy
        run_id = run.id
    await refresh_vacancy(
        run_id, SETTINGS, EnvSettings(), db, connector_factory=lambda _: connector
    )
    async with db() as s:
        return await s.get_one(Run, run_id)


async def test_refresh_updates_platform_data_keeps_manual_edits(db) -> None:
    vacancy_id = await _vacancy(db)
    fresh = NormalizedVacancy(
        external_id="42", title="New title", description_text="Now with a description",
        metadata={"company": "B"},
    )  # fmt: skip
    connector = FakeConnector(fresh)
    run = await _refresh(db, vacancy_id, connector)
    assert (run.status, run.trigger, run.vacancy_id, run.updated) == ("success", "refresh",
                                                                       vacancy_id, 1)  # fmt: skip
    assert connector.asked[0].url == "https://x/42"
    async with db() as s:
        v = await s.get_one(Vacancy, vacancy_id)
        assert v.title == "New title" and v.description_text == "Now with a description"
        assert v.source_metadata["company"] == "B" and v.effective_metadata["company"] == "Mine"


async def test_refresh_of_an_unavailable_vacancy_counts_misses(db) -> None:
    vacancy_id = await _vacancy(db)

    class Unavailable(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            raise UnavailableError("403")

    run = await _refresh(db, vacancy_id, Unavailable(None))
    assert run.status == "success" and "недоступна (1 из 3)" in run.error
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert not vacancy.is_archived and vacancy.misses == 1
        assert vacancy.source_metadata["company"] == "A"
    run = await _refresh(db, vacancy_id, FakeConnector(None))
    assert "2 из 3" in run.error
    run = await _refresh(db, vacancy_id, FakeConnector(None))
    assert "архивной" in run.error
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert vacancy.is_archived and vacancy.misses == 0


async def test_refresh_of_a_definitively_gone_vacancy_archives_it(db) -> None:
    class Gone(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            raise GoneError("rvc: вакансия не найдена")

    vacancy_id = await _vacancy(db)
    run = await _refresh(db, vacancy_id, Gone(None))
    assert run.status == "success" and "архивной" in run.error
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).is_archived


async def test_refresh_does_not_move_the_schedule(db) -> None:
    vacancy_id = await _vacancy(db)
    await _refresh(db, vacancy_id, FakeConnector(None))
    worker = Worker(EnvSettings(), db, SETTINGS)
    assert await worker._last_starts() == {}  # only source runs count


async def test_worker_runs_queued_refreshes(db) -> None:
    vacancy_id = await _vacancy(db)
    calls = []

    async def fake_refresh(run_id, *args, **kwargs):
        calls.append(run_id)
        return "success"

    async with db.begin() as s:
        run = await enqueue_refresh(s, await s.get_one(Vacancy, vacancy_id), SETTINGS)
    worker = Worker(EnvSettings(), db, SETTINGS, refresh_fn=fake_refresh)
    await worker.process_queue()
    await worker.process_queue()  # claimed once
    await asyncio.gather(*worker._tasks)
    assert calls == [run.id]


async def test_delete_without_excluding(db) -> None:
    vacancy_id = await _vacancy(db)
    async with db.begin() as s:
        assert await delete_vacancies(s, [vacancy_id], exclude=False) == 1
    async with db() as s:
        assert list(await s.scalars(select(Exclusion))) == []
        assert await s.get(Vacancy, vacancy_id) is None
