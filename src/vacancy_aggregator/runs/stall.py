"""A live run that stopped making progress cancels itself (spec 040 §5.3).

The advisory lock tells a dead run from a live one, but not a working run from a hung one: a
browser close, a stuck request or a hung Telegram client keeps the lock while nothing is saved.
The run's own process watches `runs.progress_at` (written with every batch) and cancels its task
when the pause is too long, so the lock is released and the usual sweep queues a recovery.
"""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from types import TracebackType

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.db.models import Run

log = logging.getLogger(__name__)

# How often the guard looks at the progress at most.
CHECK_INTERVAL_S = 60
# The error text of a run cancelled by the guard (status `failed`, `interrupted_at` set).
STALLED = "прервано: нет прогресса {minutes} мин"


def stalled_error(timeout_s: int) -> str:
    """The error text of a run the guard cancelled after `timeout_s` without progress."""
    return STALLED.format(minutes=max(1, round(timeout_s / 60)))


async def mark_stalled(
    sessionmaker: async_sessionmaker[AsyncSession],
    run_id: int,
    error: str,
) -> None:
    """Finalize a run the guard cancelled (spec 040 §5.3).

    The counters and lists stay as the last saved batch left them: the batch in flight is lost,
    exactly as after a killed process (spec 040 §3.4).
    """
    finished = datetime.now(UTC)
    async with sessionmaker.begin() as session:
        await session.execute(
            update(Run)
            .where(Run.id == run_id, Run.status == "running")
            .values(
                status="failed",
                finished_at=finished,
                interrupted_at=finished,
                error=error,
            )
        )


class StallGuard:
    """Cancel the current task when its run makes no progress for `timeout_s` (0: never).

    The guard suppresses the cancellation it caused itself: the run then writes `failed` and
    `interrupted_at` (see `stalled`) and finalizes as usual. A cancellation from outside (worker
    shutdown) passes through unchanged.
    """

    def __init__(
        self,
        run_id: int,
        sessionmaker: async_sessionmaker[AsyncSession],
        timeout_s: int,
    ) -> None:
        self._run_id = run_id
        self._sessionmaker = sessionmaker
        self._timeout_s = timeout_s
        self._task: asyncio.Task[object] | None = None
        self._watcher: asyncio.Task[None] | None = None
        self.stalled = False

    async def __aenter__(self) -> "StallGuard":
        if self._timeout_s > 0:
            self._task = asyncio.current_task()
            self._watcher = asyncio.create_task(self._watch())
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if self._watcher is not None:
            watcher, self._watcher = self._watcher, None
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
        if self._task is None:
            return False
        cancelled = exc_type is not None and issubclass(exc_type, asyncio.CancelledError)
        if self.stalled and cancelled:
            # Our own cancellation: the caller finalizes the run as failed and carries on.
            self._task.uncancel()
            return True
        if self.stalled and exc_type is None:
            # Caught between the body and this exit: the run finished, finalize it as stalled.
            self._task.uncancel()
            return False
        if not cancelled and self._task.cancelling():
            raise asyncio.CancelledError  # an outer caller cancelled us while we were closing
        return False

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(min(CHECK_INTERVAL_S, max(self._timeout_s / 4, 0.05)))
            try:
                progress = await self._progress()
            except Exception:
                log.exception("stall guard of run %s: failed to read the progress", self._run_id)
                continue
            if progress is None:  # finished (or gone): nothing to watch
                return
            idle = (datetime.now(UTC) - progress).total_seconds()
            if idle >= self._timeout_s:
                log.warning(
                    "run %s: no progress for %d s, cancelling (spec 040 §5.3)",
                    self._run_id,
                    int(idle),
                )
                self.stalled = True
                if self._task is not None:
                    self._task.cancel()
                return

    async def _progress(self) -> datetime | None:
        """`progress_at` of a running run; None once it is not running any more."""
        async with self._sessionmaker() as session:
            row = (
                await session.execute(
                    select(Run.status, Run.progress_at, Run.started_at).where(
                        Run.id == self._run_id
                    )
                )
            ).one_or_none()
        if row is None or row.status != "running":
            return None
        return row.progress_at or row.started_at or datetime.now(UTC)
