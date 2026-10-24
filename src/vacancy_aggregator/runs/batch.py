"""Running several sources together as one batch (one notification per batch, spec §6.1)."""

import asyncio
import uuid

from vacancy_aggregator.config import Settings
from vacancy_aggregator.connectors.base import DEFAULT_OPTIONS, FetchOptions
from vacancy_aggregator.runs.pipeline import RunInProgress, RunResult, run_source


async def run_batch(
    source_ids: list[str],
    settings: Settings,
    *,
    trigger: str,
    batch_id: uuid.UUID | None = None,
    run_ids: dict[str, int] | None = None,
    options: FetchOptions = DEFAULT_OPTIONS,
) -> list[RunResult]:
    """Run sources with `worker.concurrency` parallelism; failures never stop other sources."""
    batch_id = batch_id or uuid.uuid4()
    semaphore = asyncio.Semaphore(settings.worker.concurrency)

    async def one(source_id: str) -> RunResult:
        async with semaphore:
            try:
                return await run_source(
                    source_id,
                    settings,
                    trigger=trigger,
                    batch_id=batch_id,
                    run_id=(run_ids or {}).get(source_id),
                    options=options,
                )
            except RunInProgress:
                source = settings.source(source_id)
                return RunResult(
                    run_id=0,
                    source_id=source_id,
                    source_name=source.name or source_id,
                    trigger=trigger,
                    status="busy",
                    error="уже выполняется",
                )

    return list(await asyncio.gather(*(one(sid) for sid in source_ids)))
