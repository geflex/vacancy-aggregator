import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import func, select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.runs.queue import enqueue_runs, fail_interrupted_runs
from vacancy_aggregator.scheduler.worker import Worker, first_run_time, make_trigger

SETTINGS = parse_config(
    """
keywords: [python]
default_schedule: 2h
sources:
  - {id: a, platform: talanto}
  - {id: b, platform: rvc, schedule: "0 9 * * 1-5"}
  - {id: c, platform: hirify, enabled: false}
""",
    Path("settings.yaml"),
).settings
NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


def test_make_trigger() -> None:
    assert isinstance(make_trigger("2h"), IntervalTrigger)
    assert isinstance(make_trigger("0 9 * * 1-5"), CronTrigger)


def test_first_run_time() -> None:
    interval = make_trigger("2h")
    assert first_run_time(interval, None, NOW) == NOW + timedelta(seconds=15)
    assert first_run_time(interval, NOW - timedelta(hours=5), NOW) == NOW + timedelta(seconds=15)
    assert first_run_time(interval, NOW - timedelta(minutes=30), NOW) == NOW + timedelta(minutes=90)
    assert first_run_time(make_trigger("0 9 * * *"), None, NOW) is None


@pytest.mark.db
async def test_schedules_only_enabled_sources(db) -> None:
    worker = Worker(EnvSettings(), db, SETTINGS)
    await worker.apply_schedules()
    assert sorted(j.id for j in worker.scheduler.get_jobs()) == ["source:a", "source:b"]


@pytest.mark.db
async def test_queue_is_processed_once_per_batch(db) -> None:
    calls = []

    async def fake_run_batch(ids, settings, **kw):
        calls.append((sorted(ids), kw["trigger"], kw["run_ids"]))
        return []

    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        first = await enqueue_runs(s, ["a", "b"])
        again = await enqueue_runs(s, ["a"])  # already queued -> busy
    assert first.queued == ["a", "b"] and again.queued == [] and again.busy == ["a"]

    worker = Worker(EnvSettings(), db, SETTINGS, run_batch_fn=fake_run_batch)
    await worker.process_queue()
    await worker.process_queue()  # claimed runs are not started twice
    await asyncio.sleep(0)
    await asyncio.gather(*worker._tasks)
    assert len(calls) == 1
    ids, trigger, run_ids = calls[0]
    assert ids == ["a", "b"] and trigger == "manual" and set(run_ids) == {"a", "b"}


@pytest.mark.db
async def test_interrupted_runs_are_failed_but_live_ones_kept(db, engine) -> None:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        s.add_all(
            [
                Run(
                    source_id="a",
                    batch_id=uuid.uuid4(),
                    trigger="cli",
                    status="running",
                ),
                Run(
                    source_id="b",
                    batch_id=uuid.uuid4(),
                    trigger="cli",
                    status="running",
                ),
            ]
        )
    # "b" is really running: another connection holds its lock.
    async with engine.connect() as holder:
        await holder.scalar(select(func.pg_advisory_lock(func.hashtext("run:b"))))
        async with db.begin() as s:
            assert await fail_interrupted_runs(s) == 1
        await holder.scalar(select(func.pg_advisory_unlock(func.hashtext("run:b"))))
    async with db() as s:
        statuses = dict((await s.execute(select(Run.source_id, Run.status))).all())
    assert statuses == {"a": "failed", "b": "running"}
