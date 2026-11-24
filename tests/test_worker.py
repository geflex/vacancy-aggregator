import asyncio
import random
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from vacancy_aggregator.config import EnvSettings, Settings, parse_config
from vacancy_aggregator.db.models import NotificationDigestState, Run
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.runs.maintenance import mark_interrupted
from vacancy_aggregator.runs.queue import enqueue_runs
from vacancy_aggregator.scheduler.worker import Worker, digest_next_time, next_run_time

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


def test_interval_counts_from_the_last_run_start() -> None:
    soon = NOW + timedelta(seconds=15)
    assert next_run_time("2h", None, NOW) == soon  # never ran
    assert next_run_time("2h", NOW - timedelta(hours=5), NOW) == soon  # overdue
    # e.g. started by hand 30 minutes ago: the next one is 2h after that start
    assert next_run_time("2h", NOW - timedelta(minutes=30), NOW) == NOW + timedelta(minutes=90)


def test_cron_keeps_to_the_calendar() -> None:
    assert next_run_time("0 9 * * *", NOW - timedelta(minutes=5), NOW) == datetime(
        2026, 10, 25, 9, 0, tzinfo=UTC
    )


def test_jitter_shifts_both_ways_within_the_bound() -> None:
    rng = random.Random(1)
    base = NOW + timedelta(minutes=90)
    times = [
        next_run_time("2h", NOW - timedelta(minutes=30), NOW, timedelta(minutes=20), rng)
        for _ in range(200)
    ]
    assert all(abs(t - base) <= timedelta(minutes=20) for t in times)
    assert min(times) < base - timedelta(minutes=15) and max(times) > base + timedelta(minutes=15)
    cron = next_run_time("0 9 * * *", None, NOW, timedelta(minutes=10), rng)
    assert abs(cron - datetime(2026, 10, 25, 9, 0, tzinfo=UTC)) <= timedelta(minutes=10)


def test_jitter_must_be_less_than_the_interval() -> None:
    from vacancy_aggregator.config import ConfigError

    with pytest.raises(ConfigError, match="schedule_jitter"):
        parse_config(
            "keywords: [x]\nschedule_jitter: 2h\nsources: [{id: a, platform: rvc, schedule: 1h}]",
            Path("s.yaml"),
        )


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
            assert len(await mark_interrupted(s)) == 1
        await holder.scalar(select(func.pg_advisory_unlock(func.hashtext("run:b"))))
    async with db() as s:
        runs = list(await s.scalars(select(Run).order_by(Run.source_id)))
    assert [(r.source_id, r.status) for r in runs] == [("a", "failed"), ("b", "running")]
    assert runs[0].interrupted_at is not None and runs[1].interrupted_at is None


@pytest.mark.db
async def test_a_run_moves_the_schedule(db) -> None:
    """A manual run at 12:00 with a 2h interval: the next scheduled one is at 14:00."""

    async def fake_run_batch(ids, settings, **kw):
        async with db.begin() as s:
            s.add(Run(source_id=ids[0], batch_id=uuid.uuid4(), trigger=kw["trigger"],
                      status="success", started_at=started))  # fmt: skip
        return []

    worker = Worker(EnvSettings(), db, SETTINGS, run_batch_fn=fake_run_batch)
    worker.scheduler.start(paused=True)  # jobs are replaced only in a started scheduler
    await worker.apply_schedules()
    started = datetime.now(UTC)
    await worker._run(["a"], trigger="manual")
    job = worker.scheduler.get_job("source:a")
    assert abs(job.trigger.run_date - (started + timedelta(hours=2))) < timedelta(seconds=1)


@pytest.mark.db
async def test_stale_plan_is_replanned_instead_of_running(db) -> None:
    worker = Worker(EnvSettings(), db, SETTINGS)
    worker.scheduler.start(paused=True)
    await worker.apply_schedules()
    started = datetime.now(UTC) - timedelta(minutes=10)
    async with db.begin() as s:  # a CLI run the worker did not see
        s.add(Run(source_id="a", batch_id=uuid.uuid4(), trigger="cli", status="success",
                  started_at=started))  # fmt: skip
    await worker._on_schedule("a")
    assert worker._pending_scheduled == set()
    job = worker.scheduler.get_job("source:a")
    assert abs(job.trigger.run_date - (started + timedelta(hours=2))) < timedelta(seconds=1)


@pytest.mark.db
async def test_a_long_overdue_job_still_fires(db) -> None:
    """The host slept for hours past the planned time: the source runs on wake-up, it is not
    dropped from the schedule."""
    worker = Worker(EnvSettings(), db, SETTINGS)
    worker.scheduler.start()
    try:
        await worker.apply_schedules()
        worker.scheduler.get_job("source:a").modify(
            next_run_time=datetime.now(UTC) - timedelta(hours=7)
        )
        worker.scheduler.wakeup()
        for _ in range(50):
            if "a" in worker._pending_scheduled:
                break
            await asyncio.sleep(0.05)
        assert "a" in worker._pending_scheduled
    finally:
        if worker._flush_task:
            worker._flush_task.cancel()
        worker.scheduler.shutdown(wait=False)


OFF = parse_config(
    """
keywords: [python]
collection: {scheduled: false}
sources: [{id: a, platform: talanto}]
""",
    Path("settings.yaml"),
).settings


@pytest.mark.db
async def test_automatic_collection_off_keeps_manual_runs(db) -> None:
    calls = []

    async def fake_run_batch(ids, settings, **kw):
        calls.append((sorted(ids), kw["trigger"]))
        return []

    worker = Worker(EnvSettings(), db, OFF, run_batch_fn=fake_run_batch)
    await worker.apply_schedules()
    assert worker.scheduler.get_jobs() == []

    async with db.begin() as s:
        await sync_sources(s, OFF)
        await enqueue_runs(s, ["a"])
    await worker.process_queue()
    await asyncio.sleep(0)
    await asyncio.gather(*worker._tasks)
    assert calls == [(["a"], "manual")]

    worker.settings = SETTINGS  # turned back on: the schedule is restored
    await worker.apply_schedules()
    assert sorted(j.id for j in worker.scheduler.get_jobs()) == ["source:a", "source:b"]


def digest_settings(schedule: str = "1d") -> Settings:
    return parse_config(
        "keywords: [python]\n"
        "collection: {scheduled: false}\n"
        "notifications:\n"
        "  enabled: true\n"
        "  chat_id: 1\n"
        f"  digest: {{enabled: true, schedule: '{schedule}'}}\n"
        "sources: [{id: a, platform: talanto}]\n",
        Path("settings.yaml"),
    ).settings


DIGEST = digest_settings()


def test_digest_interval_counts_from_the_last_send() -> None:
    soon = NOW + timedelta(seconds=15)
    assert digest_next_time("1d", None, NOW) == soon  # never sent: like a source that never ran
    assert digest_next_time("1d", NOW - timedelta(days=2), NOW) == soon  # overdue: soon
    assert digest_next_time("1d", NOW - timedelta(hours=3), NOW) == NOW + timedelta(hours=21)


def test_digest_cron_keeps_to_the_calendar() -> None:
    assert digest_next_time("0 9 * * *", NOW - timedelta(days=2), NOW) == datetime(
        2026, 10, 25, 9, 0, tzinfo=UTC
    )


def test_a_retry_waits_a_full_interval_even_when_overdue() -> None:
    # The attempt failed: retrying at once would spin, so the next one is a full interval away.
    overdue = NOW - timedelta(days=2)
    assert digest_next_time("1d", overdue, NOW, retry=True) == NOW + timedelta(days=1)
    assert digest_next_time("0 9 * * *", NOW, NOW, retry=True) == datetime(
        2026, 10, 25, 9, 0, tzinfo=UTC
    )


async def set_last_sent(db, at: datetime) -> None:
    async with db.begin() as session:
        await session.merge(NotificationDigestState(key="digest", last_sent_at=at))


def digest_at(worker: Worker) -> datetime:
    job = worker.scheduler.get_job("digest")
    assert job is not None
    return job.trigger.run_date


@pytest.mark.db
async def test_the_digest_is_scheduled_without_collection(db) -> None:
    worker = Worker(EnvSettings(), db, DIGEST)
    await worker.apply_schedules()
    # Collection is off, the digest is not (spec 039 §6).
    assert [job.id for job in worker.scheduler.get_jobs()] == ["digest"]
    # Never sent: soon, not a full interval after the start (spec 039 §6).
    assert digest_at(worker) <= datetime.now(UTC) + timedelta(minutes=1)


@pytest.mark.db
async def test_a_restart_does_not_postpone_the_digest(db) -> None:
    sent = datetime.now(UTC) - timedelta(hours=3)
    await set_last_sent(db, sent)
    worker = Worker(EnvSettings(), db, digest_settings("4h"))
    await worker.apply_schedules()
    # 3 hours after the last send: one hour left, not four (spec 039 §6).
    assert abs(digest_at(worker) - (sent + timedelta(hours=4))) < timedelta(seconds=5)


@pytest.mark.db
async def test_an_overdue_digest_goes_out_soon(db) -> None:
    await set_last_sent(db, datetime.now(UTC) - timedelta(hours=10))
    worker = Worker(EnvSettings(), db, digest_settings("4h"))
    await worker.apply_schedules()
    assert digest_at(worker) <= datetime.now(UTC) + timedelta(minutes=1)


@pytest.mark.db
async def test_a_failed_digest_is_retried_a_full_interval_later(db, monkeypatch) -> None:
    from vacancy_aggregator.notify import digest

    async def failed(*args, **kw):
        return digest.DigestResult(error="telegram is down")

    monkeypatch.setattr(digest, "run_digest", failed)
    await set_last_sent(db, datetime.now(UTC) - timedelta(hours=10))
    worker = Worker(EnvSettings(), db, digest_settings("4h"))

    await worker._digest()

    # The state did not move, but the run is not retried at once (spec 039 §6).
    assert abs(digest_at(worker) - (datetime.now(UTC) + timedelta(hours=4))) < timedelta(minutes=1)


@pytest.mark.db
async def test_no_digest_job_when_disabled(db) -> None:
    worker = Worker(EnvSettings(), db, SETTINGS)
    await worker.apply_schedules()
    assert worker.scheduler.get_job("digest") is None


FAST_STOP = parse_config(
    """
keywords: [python]
worker: {shutdown_grace_s: 0}
sources: [{id: a, platform: talanto}]
""",
    Path("settings.yaml"),
).settings


@pytest.mark.db
async def test_shutdown_cancels_runs_after_the_grace(db) -> None:
    worker = Worker(EnvSettings(), db, FAST_STOP)
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def long_run() -> None:
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    task = asyncio.ensure_future(long_run())
    worker._tasks.add(task)
    await started.wait()
    worker._request_stop()
    await worker._drain()
    assert cancelled.is_set() and task.cancelled()
