"""`va worker`: schedules, manual run queue and live config reload (spec §6, §9; plan §6)."""

import asyncio
import contextlib
import logging
import random
import signal
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import asyncpg
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from watchfiles import awatch

from vacancy_aggregator.config import (
    ConfigError,
    EnvSettings,
    Settings,
    load_config,
)
from vacancy_aggregator.config.models import schedule_interval
from vacancy_aggregator.db.models import Run
from vacancy_aggregator.domain.autolink import maintain
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import reextract_stale
from vacancy_aggregator.places import get_place_store
from vacancy_aggregator.runs.maintenance import (
    INTERRUPTED_STOP,
    SWEEP_INTERVAL_S,
    enqueue_recoveries,
    mark_interrupted,
)
from vacancy_aggregator.runs.pipeline import RunResult
from vacancy_aggregator.runs.queue import CHANNEL, queued_batches, queued_refreshes
from vacancy_aggregator.runs.refresh import refresh_vacancy
from vacancy_aggregator.scheduler.batch import run_batch
from vacancy_aggregator.skills import get_skill_store
from vacancy_aggregator.specializations import get_specialization_store

log = logging.getLogger(__name__)

# Schedule firings within this window are combined into one batch (one notification).
BATCH_WINDOW_S = 60
POLL_INTERVAL_S = 10
DEDUP_INTERVAL_S = 300  # a safety net: settings changes wake the dedup task at once
FIRST_RUN_DELAY_S = 15

RunBatch = Callable[..., Awaitable[list[RunResult]]]


def next_run_time(
    schedule: str,
    last_start: datetime | None,
    now: datetime,
    jitter: timedelta = timedelta(0),
    rng: random.Random | None = None,
) -> datetime:
    """When a source runs next (spec §6).

    Interval: from the start of its last run (any trigger), so a manual run moves the schedule;
    never ran — soon after startup. Cron: the next cron time. Both are shifted by a random value
    in [-jitter, +jitter], and never earlier than `FIRST_RUN_DELAY_S` from now.
    """
    soon = now + timedelta(seconds=FIRST_RUN_DELAY_S)
    interval = schedule_interval(schedule)
    if interval is None:
        base = CronTrigger.from_crontab(schedule, timezone=UTC).get_next_fire_time(None, now)
    elif last_start is None:
        return soon
    else:
        base = last_start + interval
    shift = (rng or random).uniform(-1, 1) * jitter.total_seconds()
    return max(soon, base + timedelta(seconds=shift))


def digest_next_time(
    schedule: str, last_sent: datetime | None, now: datetime, *, retry: bool = False
) -> datetime:
    """When the digest goes out next (spec 039 §6).

    An interval is counted from the last send, so a restart or a settings save does not postpone
    the digest; a missed or never-sent one goes out soon, like a source that never ran. `retry`
    is for a firing that did not happen or failed: the next attempt is a full interval away.
    """
    interval = schedule_interval(schedule)
    if interval is None:
        return next_run_time(schedule, None, now)
    return now + interval if retry else next_run_time(schedule, last_sent, now)


class Worker:
    def __init__(
        self,
        env: EnvSettings,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        run_batch_fn: RunBatch = run_batch,
        refresh_fn: Callable[..., Awaitable[str]] = refresh_vacancy,
    ) -> None:
        self.env = env
        self.sessionmaker = sessionmaker
        self.settings = settings
        self.run_batch_fn = run_batch_fn
        self.refresh_fn = refresh_fn
        self.scheduler = AsyncIOScheduler(timezone=UTC)
        self.semaphore = asyncio.Semaphore(settings.worker.concurrency)
        self._pending_scheduled: set[str] = set()
        self._flush_task: asyncio.Task[None] | None = None
        self._claimed_runs: set[int] = set()
        # The last run start each source's next run was planned from: a newer one (e.g. a CLI
        # run) at fire time means the plan is stale.
        self._planned_from: dict[str, datetime | None] = {}
        self._wakeup = asyncio.Event()
        self._dedup_wakeup = asyncio.Event()
        self._skills_wakeup = asyncio.Event()
        self._tasks: set[asyncio.Task[object]] = set()
        self._digesting = False
        self._stopping = False
        self._stop = asyncio.Event()

    # --- scheduling ---------------------------------------------------------------------------

    async def _last_starts(self, source_ids: list[str] | None = None) -> dict[str, datetime]:
        # One-vacancy refreshes do not count: they do not move the schedule (spec §8.3).
        stmt = (
            select(Run.source_id, func.max(Run.started_at))
            .where(~Run.one_vacancy())
            .group_by(Run.source_id)
        )
        if source_ids is not None:
            stmt = stmt.where(Run.source_id.in_(source_ids))
        async with self.sessionmaker() as session:
            return {sid: at for sid, at in (await session.execute(stmt)).all() if at}

    def _plan(self, source_id: str, last_start: datetime | None) -> None:
        """(Re)place the source's single job at its next run time."""
        if not self.settings.collection.scheduled:
            return
        source = next((s for s in self.settings.sources if s.id == source_id), None)
        if source is None or not source.enabled:
            return
        at = next_run_time(
            self.settings.schedule_for(source),
            last_start,
            datetime.now(UTC),
            self.settings.jitter_for(source),
        )
        self._planned_from[source_id] = last_start
        self.scheduler.add_job(
            self._on_schedule,
            DateTrigger(at, timezone=UTC),
            args=[source_id],
            id=f"source:{source_id}",
            replace_existing=True,
            # A late firing (the host slept, the loop was busy) still runs: a skipped date job
            # would be dropped without a replan, and the source would never run again.
            misfire_grace_time=None,
            coalesce=True,
        )
        log.debug("source %s: next run at %s", source_id, at.isoformat())

    async def apply_schedules(self) -> None:
        async with self.sessionmaker.begin() as session:
            await sync_sources(session, self.settings)
        self.scheduler.remove_all_jobs()
        self._planned_from.clear()
        if self.settings.collection.scheduled:
            last_starts = await self._last_starts()
            for source in self.settings.sources:
                self._plan(source.id, last_starts.get(source.id))
            log.info("scheduled %d sources", len(self.scheduler.get_jobs()))
        else:
            log.info("automatic collection is off: no source is scheduled")
        await self._plan_digest()

    async def _plan_digest(self, *, retry: bool = False) -> None:
        """The digest job, independent of `collection.scheduled` (spec 039 §6).

        One next firing, planned from the last send (spec 039 §6): a restart or a settings save
        does not postpone the digest.
        """
        cfg = self.settings.notifications
        if not cfg.enabled or not cfg.digest.enabled:
            return
        from vacancy_aggregator.notify.digest import last_sent

        schedule = cfg.digest.schedule
        # The state row is the anchor of an interval; cron follows the calendar (spec 039 §6).
        interval = schedule_interval(schedule)
        last = None if retry or interval is None else await last_sent(self.sessionmaker)
        at = digest_next_time(schedule, last, datetime.now(UTC), retry=retry)
        self.scheduler.add_job(
            self._digest,
            DateTrigger(at, timezone=UTC),
            id="digest",
            replace_existing=True,
            misfire_grace_time=None,
            coalesce=True,
        )
        log.info("notification digest scheduled: %s, next at %s", cfg.digest.schedule, at)

    async def _digest(self) -> None:
        from vacancy_aggregator.notify.digest import run_digest

        if self._digesting:  # a slow send must not overlap the next firing
            log.warning("digest is still running, skipping this firing")
            await self._plan_digest(retry=True)
            return
        self._digesting = True
        failed = True
        try:
            result = await run_digest(self.settings, self.env, self.sessionmaker)
            failed = bool(result.error)
            if result.error:
                log.warning("digest failed: %s", result.error)
            elif result.sent:
                log.info("digest sent")
        except Exception:
            log.exception("digest failed")
        finally:
            self._digesting = False
            try:
                await self._plan_digest(retry=failed)
            except Exception:  # the state was read: fall back without the database
                log.exception("failed to plan the next digest")
                await self._plan_digest(retry=True)

    async def replan(self, source_ids: list[str]) -> None:
        """After runs (any trigger): count the next ones from their start."""
        last_starts = await self._last_starts(source_ids)
        for source_id in source_ids:
            self._plan(source_id, last_starts.get(source_id))

    async def _on_schedule(self, source_id: str) -> None:
        last_start = (await self._last_starts([source_id])).get(source_id)
        if last_start != self._planned_from.get(source_id):
            self._plan(source_id, last_start)  # it ran meanwhile (e.g. from the CLI)
            return
        self._pending_scheduled.add(source_id)
        if self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._flush_scheduled())

    async def _flush_scheduled(self) -> None:
        await asyncio.sleep(BATCH_WINDOW_S)
        ids, self._pending_scheduled = sorted(self._pending_scheduled), set()
        if self._stopping or not self.settings.collection.scheduled:
            return
        enabled = {s.id for s in self.settings.sources if s.enabled}
        ids = [i for i in ids if i in enabled]
        if ids:
            log.info("scheduled batch: %s", ", ".join(ids))
            self._spawn(self._run(ids, trigger="schedule"))

    # --- manual queue -------------------------------------------------------------------------

    async def process_queue(self) -> None:
        if self._stopping:
            return
        async with self.sessionmaker() as session:
            batches = await queued_batches(session)
            refreshes = await queued_refreshes(session)
        for run_id in refreshes:
            if run_id not in self._claimed_runs:
                self._claimed_runs.add(run_id)
                self._spawn(self._refresh(run_id))
        known = {s.id for s in self.settings.sources}
        for batch_id, batch in batches.items():
            runs = {sid: rid for sid, rid in batch.runs.items() if rid not in self._claimed_runs}
            if not runs:
                continue
            self._claimed_runs.update(runs.values())
            unknown = [sid for sid in runs if sid not in known]
            if unknown:
                log.warning("queued runs for unknown sources ignored: %s", unknown)
            runs = {sid: rid for sid, rid in runs.items() if sid in known}
            if runs:
                self._spawn(
                    self._run(list(runs), trigger=batch.trigger, batch_id=batch_id, run_ids=runs)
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
            self._dedup_wakeup.set()

    # --- skills, specializations and places registries ---------------------------------------

    async def _watch_skills(self) -> None:
        files = (self.env.skills_path, self.env.specializations_path, self.env.places_path)
        paths = {str(p.resolve()) for p in files}
        dirs = {str(p.resolve().parent) for p in files}
        async for _ in awatch(*dirs, watch_filter=lambda _, p: p in paths):
            self._skills_wakeup.set()

    async def _skills_loop(self) -> None:
        """Metadata follows the skills, specializations and places registries (spec 007 §3.3,
        013 §3, 022 §3.3): at start, on file changes and periodically; a file with errors keeps
        the previous one."""
        skills, specializations, places = (
            get_skill_store(),
            get_specialization_store(),
            get_place_store(),
        )
        stores = (skills, specializations, places)
        reported: dict[object, list[str]] = {}
        while True:
            self._skills_wakeup.clear()
            try:
                for store in stores:
                    store.load()
                    if store.errors != reported.get(store, []):
                        reported[store] = store.errors
                        for error in store.errors:
                            log.error("%s: %s (the previous registry stays)", store.path, error)
                processed, changed = await reextract_stale(
                    self.sessionmaker, skills.load, specializations.load, places.load
                )
                if processed:
                    log.info("skills: %d vacancies re-extracted, %d changed", processed, changed)
            except Exception:
                log.exception("re-extraction failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._skills_wakeup.wait(), DEDUP_INTERVAL_S)

    # --- dedup --------------------------------------------------------------------------------

    async def _dedup_loop(self) -> None:
        """Stored similar pairs and auto links follow the settings (spec 004 §2, §3.5)."""
        while True:
            self._dedup_wakeup.clear()
            try:
                # The live config: a change during the pass restarts it with the new one.
                recomputed, linked = await maintain(self.sessionmaker, lambda: self.settings.dedup)
                if recomputed or linked:
                    log.info("dedup: %d vacancies recomputed, %d auto-linked", recomputed, linked)
            except Exception:
                log.exception("dedup maintenance failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._dedup_wakeup.wait(), DEDUP_INTERVAL_S)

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
        try:
            await self.replan(source_ids)
        except Exception:
            log.exception("failed to replan %s", source_ids)

    async def _refresh(self, run_id: int) -> None:
        async with self.semaphore:
            try:
                await self.refresh_fn(run_id, self.settings, self.env, self.sessionmaker)
            except Exception:
                log.exception("refresh run %s failed", run_id)

    def _spawn(self, coro: Awaitable[object]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- upkeep -------------------------------------------------------------------------------

    async def _maintain(self) -> None:
        """Mark dead runs, recover them and deliver missed messages (spec 040 §5, §6.3)."""
        async with self.sessionmaker.begin() as session:
            interrupted = await mark_interrupted(session)
            if interrupted:
                log.warning("marked %d interrupted runs as failed", len(interrupted))
            await enqueue_recoveries(session, self.settings)
        from vacancy_aggregator.notify.telegram_bot import send_pending

        try:
            sent = await send_pending(self.settings, self.env, self.sessionmaker)
            if sent:
                log.info("sent %d pending notifications", sent)
        except Exception:
            log.exception("failed to deliver pending notifications")

    async def _maintenance_loop(self) -> None:
        while not self._stopping:
            try:
                await self._maintain()
            except Exception:
                log.exception("run maintenance failed")
            if self._stopping:
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), SWEEP_INTERVAL_S)

    def _request_stop(self) -> None:
        self._stopping = True
        self._stop.set()

    async def _drain(self) -> None:
        """Give the active runs the shutdown grace; cancel the rest (spec 040 §6.1)."""
        tasks = {task for task in self._tasks if not task.done()}
        if not tasks:
            return
        grace = self.settings.worker.shutdown_grace_s
        log.info("waiting up to %ss for %d active runs", grace, len(tasks))
        _, pending = await asyncio.wait(tasks, timeout=grace)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, ValueError):
                loop.add_signal_handler(sig, self._request_stop)
        self.scheduler.start()  # before the jobs: replace_existing works on a started scheduler
        await self.apply_schedules()
        try:
            await self._maintain()
        except Exception:
            log.exception("startup maintenance failed")
        tasks = [
            asyncio.create_task(coro)
            for coro in (
                self._listen(),
                self._queue_loop(),
                self._watch_config(),
                self._dedup_loop(),
                self._watch_skills(),
                self._skills_loop(),
                self._maintenance_loop(),
            )
        ]
        stop = asyncio.create_task(self._stop.wait())
        try:
            await asyncio.wait([stop, *tasks], return_when=asyncio.FIRST_COMPLETED)
            if not self._stop.is_set():
                log.error("a worker loop stopped unexpectedly")
        finally:
            self._request_stop()
            self.scheduler.shutdown(wait=False)
            await self._drain()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            stop.cancel()
            async with self.sessionmaker.begin() as session:
                interrupted = await mark_interrupted(session, error=INTERRUPTED_STOP)
            if interrupted:
                log.warning("marked %d runs as failed on shutdown", len(interrupted))
            from vacancy_aggregator.connectors.browser import runtime

            await runtime.shutdown()
