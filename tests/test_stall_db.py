"""Spec 040 §5.3: a live run without progress cancels itself and releases its lock."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors.base import Connector, NormalizedVacancy, RunContext
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.runs import pipeline
from vacancy_aggregator.runs.locks import source_key, try_lock, unlock
from vacancy_aggregator.runs.pipeline import run_source
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    """
keywords: [python]
worker: {stall_timeout_s: 1}
sources:
  - {id: fake, platform: talanto}
  - {id: rvc, platform: rvc}
""",
    Path("settings.yaml"),
).settings


class HangingConnector(Connector):
    """Fetches forever without saving anything: the stall the guard is for."""

    platform = "talanto"

    def __init__(self) -> None:
        self.closed = False

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        await asyncio.Event().wait()
        yield  # pragma: no cover - never reached

    async def close(self) -> None:
        self.closed = True


class HangingOneConnector(HangingConnector):
    """`fetch_one` never returns: a hung one-vacancy run."""

    async def fetch_one(self, ctx, vacancy):  # pragma: no cover - never returns
        await asyncio.Event().wait()
        return None


class SlowConnector(HangingConnector):
    """Saves a vacancy every `delay` s: a long but live run."""

    def __init__(self, count: int, delay: float) -> None:
        super().__init__()
        self.count, self.delay = count, delay

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        for number in range(self.count):
            await asyncio.sleep(self.delay)
            yield NormalizedVacancy(external_id=str(number), title=f"Python {number}")


async def _run(db, connector: Connector, source: str = "fake"):
    return await asyncio.wait_for(
        run_source(
            source,
            SETTINGS,
            env=EnvSettings(),
            sessionmaker=db,
            connector_factory=lambda _: connector,
        ),
        timeout=15,
    )


async def test_a_run_without_progress_is_failed_and_unlocked(db) -> None:
    connector = HangingConnector()
    result = await _run(db, connector)

    assert result.status == "failed"
    assert "нет прогресса" in (result.error or "")
    assert connector.closed  # the cancellation unwound the connector
    async with db() as session:
        run = await session.get_one(Run, result.run_id)
    assert run.status == "failed"
    assert run.interrupted_at is not None and run.finished_at is not None
    # The lock is free: the next run of the source is not blocked (spec 040 §5.3).
    async with db() as session:
        assert await try_lock(session, source_key("fake"))
        await unlock(session, source_key("fake"))


async def test_a_long_run_with_progress_is_not_cancelled(db, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "BATCH_SIZE", 1)  # progress is saved with every item
    connector = SlowConnector(count=4, delay=0.4)

    result = await _run(db, connector)

    assert result.status == "success", result.error
    assert result.created == 4
    async with db() as session:
        run = await session.get_one(Run, result.run_id)
    assert run.status == "success" and run.interrupted_at is None
    assert run.progress_at is not None and run.progress_at > run.started_at


async def test_a_stalled_one_vacancy_run_is_failed(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        stored = await upsert_vacancy(
            session,
            "rvc",
            NormalizedVacancy(external_id="42", title="Old", url="https://x/42"),
        )
        run = await enqueue_refresh(
            session, await session.get_one(Vacancy, stored.vacancy_id), SETTINGS
        )
        run_id = run.id

    connector = HangingOneConnector()
    status = await asyncio.wait_for(
        refresh_vacancy(run_id, SETTINGS, EnvSettings(), db, connector_factory=lambda _: connector),
        timeout=15,
    )

    assert status == "failed"
    async with db() as session:
        run = await session.get_one(Run, run_id)
    assert run.status == "failed"
    assert run.interrupted_at is not None and "нет прогресса" in (run.error or "")


async def test_the_stall_text_names_the_timeout() -> None:
    from vacancy_aggregator.runs.stall import stalled_error

    assert stalled_error(1200) == "прервано: нет прогресса 20 мин"
    assert stalled_error(1) == "прервано: нет прогресса 1 мин"
