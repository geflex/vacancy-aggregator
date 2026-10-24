"""`va worker`: schedules, manual run queue and live config reload (spec §6, §9; plan §6)."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import asyncpg
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from watchfiles import awatch

from vacancy_aggregator.config import (
    ConfigError,
    EnvSettings,
    Settings,
    load_config,
    parse_duration,
)
from vacancy_aggregator.db.models import Source
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.runs.batch import run_batch
from vacancy_aggregator.runs.pipeline import RunResult
from vacancy_aggregator.runs.queue import CHANNEL, fail_interrupted_runs, queued_batches

log = logging.getLogger(__name__)

# Schedule firings within this window are combined into one batch (one notification).
BATCH_WINDOW_S = 60
POLL_INTERVAL_S = 10
FIRST_RUN_DELAY_S = 15

RunBatch = Callable[..., Awaitable[list[RunResult]]]


def make_trigger(schedule: str) -> BaseTrigger:
    try:
        return IntervalTrigger(seconds=int(parse_duration(schedule).total_seconds()))
    except ValueError:
        return CronTrigger.from_crontab(schedule)


def first_run_time(
    trigger: BaseTrigger, last_run_at: datetime | None, now: datetime
) -> datetime | None:
    """Interval sources resume where they left off: overdue ones start soon after startup."""
    if not isinstance(trigger, IntervalTrigger):
        return None  # cron: the trigger knows best
    soon = now + timedelta(seconds=FIRST_RUN_DELAY_S)
    if last_run_at is None:
        return soon
    return max(soon, last_run_at + trigger.interval)


class Worker:
    def __init__(
        self,
        env: EnvSettings,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        run_batch_fn: RunBatch = run_batch,
    ) -> None:
        self.env = env
        self.sessionmaker = sessionmaker
        self.settings = settings
        self.run_batch_fn = run_batch_fn
        self.scheduler = AsyncIOScheduler(timezone=UTC)
        self.semaphore = asyncio.Semaphore(settings.worker.concurrency)
        self._pending_scheduled: set[str] = set()
        self._flush_task: asyncio.Task[None] | None = None
        self._claimed_runs: set[int] = set()
        self._wakeup = asyncio.Event()
        self._tasks: set[asyncio.Task[object]] = set()

    # --- scheduling ---------------------------------------------------------------------------

    async def apply_schedules(self) -> None:
        async with self.sessionmaker.begin() as session:
            await sync_sources(session, self.settings)
            last_runs = dict((await session.execute(select(Source.id, Source.last_run_at))).all())
        self.scheduler.remove_all_jobs()
        now = datetime.now(UTC)
        for source in self.settings.sources:
            if not source.enabled:
                continue
            trigger = make_trigger(self.settings.schedule_for(source))
            self.scheduler.add_job(
                self._on_schedule,
                trigger,
                args=[source.id],
                id=f"source:{source.id}",
                next_run_time=first_run_time(trigger, last_runs.get(source.id), now)
                or trigger.get_next_fire_time(None, now),
                coalesce=True,
                max_instances=1,
                misfire_grace_time=3600,
            )
        log.info("scheduled %d sources", len(self.scheduler.get_jobs()))

    async def _on_schedule(self, source_id: str) -> None:
        self._pending_scheduled.add(source_id)
        if self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._flush_scheduled())

    async def _flush_scheduled(self) -> None:
        await asyncio.sleep(BATCH_WINDOW_S)
        ids, self._pending_scheduled = sorted(self._pending_scheduled), set()
        enabled = {s.id for s in self.settings.sources if s.enabled}
        ids = [i for i in ids if i in enabled]
        if ids:
            log.info("scheduled batch: %s", ", ".join(ids))
            self._spawn(self._run(ids, trigger="schedule"))

    # --- manual queue -------------------------------------------------------------------------

    async def process_queue(self) -> None:
        async with self.sessionmaker() as session:
            batches = await queued_batches(session)
        known = {s.id for s in self.settings.sources}
        for batch_id, runs in batches.items():
            runs = {sid: rid for sid, rid in runs.items() if rid not in self._claimed_runs}
            if not runs:
                continue
            self._claimed_runs.update(runs.values())
            unknown = [sid for sid in runs if sid not in known]
            if unknown:
                log.warning("queued runs for unknown sources ignored: %s", unknown)
            runs = {sid: rid for sid, rid in runs.items() if sid in known}
            if runs:
                self._spawn(
                    self._run(list(runs), trigger="manual", batch_id=batch_id, run_ids=runs)
                )

    async def _listen(self) -> None:
        dsn = self.env.database_url.replace("postgresql+asyncpg://", "postgresql://")
        while True:
            try:
                conn = await asyncpg.connect(dsn)
                closed = asyncio.Event()
                conn.add_termination_listener(lambda _, done=closed: done.set())
                await conn.add_listener(CHANNEL, lambda *_: self._wakeup.set())
                log.info("listening for manual runs")
                await closed.wait()
                log.warning("LISTEN connection closed, reconnecting")
            except (OSError, asyncpg.PostgresError) as exc:
                log.warning("LISTEN connection lost (%s), retrying", exc)
                await asyncio.sleep(5)

    async def _queue_loop(self) -> None:
        while True:
            try:
                await self.process_queue()
            except Exception:
                log.exception("failed to process the run queue")
            self._wakeup.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wakeup.wait(), POLL_INTERVAL_S)

    # --- config reload ------------------------------------------------------------------------

    async def _watch_config(self) -> None:
        from vacancy_aggregator.notify.telegram_bot import notify_text

        path = self.env.config_path.resolve()
        async for _ in awatch(path.parent, watch_filter=lambda _, p: p == str(path)):
            try:
                loaded = load_config(path)
            except ConfigError as exc:
                log.error("settings.yaml is invalid, keeping the previous config: %s", exc)
                await notify_text(
                    "❌ settings.yaml невалиден, применяются прежние настройки:\n"
                    + "\n".join(f"• {e}" for e in exc.errors),
                    self.settings,
                    self.env,
                )
                continue
            log.info("settings.yaml changed, re-applying")
            self.settings = loaded.settings
            await self.apply_schedules()

    # --- running ------------------------------------------------------------------------------

    async def _run(
        self,
        source_ids: list[str],
        *,
        trigger: str,
        batch_id: uuid.UUID | None = None,
        run_ids: dict[str, int] | None = None,
    ) -> None:
        try:
            await self.run_batch_fn(
                source_ids,
                self.settings,
                trigger=trigger,
                batch_id=batch_id,
                run_ids=run_ids,
                semaphore=self.semaphore,
            )
        except Exception:
            log.exception("batch %s failed", source_ids)

    def _spawn(self, coro: Awaitable[object]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run_forever(self) -> None:
        async with self.sessionmaker.begin() as session:
            interrupted = await fail_interrupted_runs(session)
        if interrupted:
            log.warning("marked %d interrupted runs as failed", interrupted)
        await self.apply_schedules()
        self.scheduler.start()
        try:
            await asyncio.gather(self._listen(), self._queue_loop(), self._watch_config())
        finally:
            self.scheduler.shutdown(wait=False)
            from vacancy_aggregator.connectors.browser import runtime

            await runtime.shutdown()
