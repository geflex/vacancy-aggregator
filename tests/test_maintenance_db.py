"""Spec 040 §5: interrupted runs and their recovery."""

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.runs.maintenance import (
    INTERRUPTED_ONE,
    INTERRUPTED_STOP,
    enqueue_recoveries,
    mark_interrupted,
)
from vacancy_aggregator.scheduler.worker import Worker

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: a, platform: talanto}
  - {id: b, platform: rvc}
  - {id: off, platform: hirify, enabled: false}
""",
    Path("settings.yaml"),
).settings

OFF = parse_config(
    """
keywords: [python]
collection: {scheduled: false}
sources: [{id: a, platform: talanto}]
""",
    Path("settings.yaml"),
).settings

NOW = datetime.now(UTC)


def source_run(source_id: str = "a", **kw) -> Run:
    return Run(
        source_id=source_id,
        batch_id=uuid.uuid4(),
        trigger=kw.pop("trigger", "cli"),
        status=kw.pop("status", "running"),
        started_at=NOW,
        **kw,
    )


def one_vacancy_run() -> Run:
    return Run(
        source_id="a",
        batch_id=uuid.uuid4(),
        trigger="refresh",
        status="running",
        started_at=NOW,
        link="https://talanto.work/vacancy/1",
    )


async def test_a_one_vacancy_run_is_interrupted_by_its_own_lock(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        run = one_vacancy_run()
        session.add(run)
        await session.flush()
        run_id = run.id
    async with db.begin() as session:
        assert await mark_interrupted(session) == [run_id]
    async with db() as session:
        saved = await session.get_one(Run, run_id)
    assert saved.status == "failed" and saved.interrupted_at is not None
    assert saved.error == INTERRUPTED_ONE


async def test_a_live_one_vacancy_run_is_kept(db, engine) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        run = one_vacancy_run()
        session.add(run)
        await session.flush()
        run_id = run.id
    key = func.hashtext(f"run-vacancy:{run_id}")
    async with engine.connect() as holder:
        await holder.scalar(select(func.pg_advisory_lock(key)))
        async with db.begin() as session:
            assert await mark_interrupted(session) == []
        await holder.scalar(select(func.pg_advisory_unlock(key)))
    async with db() as session:
        assert (await session.get_one(Run, run_id)).status == "running"


async def test_the_shutdown_error_is_recorded(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        run = source_run()
        session.add(run)
        await session.flush()
        run_id = run.id
    async with db.begin() as session:
        assert await mark_interrupted(session, error=INTERRUPTED_STOP) == [run_id]
    async with db() as session:
        saved = await session.get_one(Run, run_id)
    assert saved.status == "failed" and saved.error == INTERRUPTED_STOP
    assert saved.interrupted_at is not None


async def test_a_recovery_run_is_queued_once(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        interrupted = source_run(status="failed", interrupted_at=NOW)
        session.add(interrupted)
        await session.flush()
        interrupted_id = interrupted.id
    async with db.begin() as session:
        batch_id = await enqueue_recoveries(session, SETTINGS)
    assert batch_id is not None
    async with db() as session:
        recovery = await session.scalar(select(Run).where(Run.trigger == "recovery"))
    assert recovery is not None
    assert recovery.source_id == "a" and recovery.status == "queued"
    assert recovery.batch_id == batch_id and recovery.recovery_of_id == interrupted_id
    async with db.begin() as session:
        assert await enqueue_recoveries(session, SETTINGS) is None  # at most once


async def test_no_recovery_when_collection_is_off(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, OFF)
        session.add(source_run(status="failed", interrupted_at=NOW))
    async with db.begin() as session:
        assert await enqueue_recoveries(session, OFF) is None


async def test_no_recovery_for_a_disabled_source(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        session.add(source_run("off", status="failed", interrupted_at=NOW))
    async with db.begin() as session:
        assert await enqueue_recoveries(session, SETTINGS) is None


async def test_no_recovery_when_the_latest_run_is_not_interrupted(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        session.add(source_run(status="failed", interrupted_at=NOW))  # an older one
        session.add(
            Run(
                source_id="a",
                batch_id=uuid.uuid4(),
                trigger="schedule",
                status="success",
                started_at=NOW,
                finished_at=NOW,
            )
        )
    async with db.begin() as session:
        assert await enqueue_recoveries(session, SETTINGS) is None


async def test_no_recovery_while_the_source_is_active(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        session.add(source_run(status="failed", interrupted_at=NOW))
        session.add(Run(source_id="a", batch_id=uuid.uuid4(), trigger="manual", status="queued"))
    async with db.begin() as session:
        assert await enqueue_recoveries(session, SETTINGS) is None


async def test_the_queue_keeps_the_recovery_trigger(db) -> None:
    async with db.begin() as session:
        await sync_sources(session, SETTINGS)
        session.add(source_run(status="failed", interrupted_at=NOW))
    async with db.begin() as session:
        await enqueue_recoveries(session, SETTINGS)
    calls = []

    async def fake_run_batch(ids, settings, **kw):
        calls.append((sorted(ids), kw["trigger"]))
        return []

    worker = Worker(EnvSettings(), db, SETTINGS, run_batch_fn=fake_run_batch)
    await worker.process_queue()
    await asyncio.gather(*worker._tasks)
    assert calls == [(["a"], "recovery")]


NOTIFY = parse_config(
    """
keywords: [python]
notifications:
  enabled: true
  chat_id: 1
  template: "{% for s in new_sets %}{% for v in s.items %}{{ v.title }} | {% endfor %}{% endfor %}"
sources: [{id: fake, platform: talanto}]
""",
    Path("settings.yaml"),
).settings


async def test_the_sweep_reports_the_interrupted_run_and_queues_its_recovery(
    db, monkeypatch
) -> None:
    from test_pipeline import FakeConnector, item

    from vacancy_aggregator.notify import telegram_bot
    from vacancy_aggregator.runs.pipeline import run_source

    async def collect_fake():
        return await run_source(
            "fake",
            NOTIFY,
            env=EnvSettings(),
            sessionmaker=db,
            connector_factory=lambda _: FakeConnector([item("1", "Python dev")]),
        )

    calls: list[str] = []

    async def fake_send(token, chat_id, text, **kw):
        calls.append(text)

    monkeypatch.setattr(telegram_bot, "send_message", fake_send)
    result = await collect_fake()
    # The process died after the run's counters and lists were committed.
    async with db.begin() as session:
        run = await session.get_one(Run, result.run_id)
        run.status, run.finished_at, run.interrupted_at = "running", None, None
        run.notified_at = None
    async with db.begin() as session:
        await sync_sources(session, NOTIFY)
    worker = Worker(EnvSettings(telegram_bot_token="123:abc"), db, NOTIFY)
    await worker._maintain()
    assert calls and "Python dev" in calls[0]
    async with db() as session:
        interrupted = await session.get_one(Run, result.run_id)
        recovery = await session.scalar(select(Run).where(Run.trigger == "recovery"))
    assert interrupted.status == "failed" and interrupted.notified_at is not None
    assert recovery is not None and recovery.recovery_of_id == result.run_id
