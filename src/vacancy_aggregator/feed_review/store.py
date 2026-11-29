"""Database access of feed review runs, items, actions and counts (spec 052 §4)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import (
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
    Source,
    Vacancy,
)
from vacancy_aggregator.db.session import rowcount
from vacancy_aggregator.feed_review.snapshot import Snapshot

HEARTBEAT_STALE_AFTER = timedelta(minutes=10)


class RunNotFound(LookupError):
    pass


class ItemNotFound(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


async def add_run(session: AsyncSession, run: FeedReviewRun) -> FeedReviewRun:
    session.add(run)
    await session.flush()
    return run


async def flush(session: AsyncSession) -> None:
    await session.flush()


async def get_vacancy(session: AsyncSession, vacancy_id: int) -> Vacancy | None:
    return await session.get(Vacancy, vacancy_id)


async def get_source(session: AsyncSession, source_id: str) -> Source | None:
    return await session.get(Source, source_id)


async def get_action(session: AsyncSession, run_id: int, action_id: int) -> FeedReviewAction | None:
    row = await session.get(FeedReviewAction, action_id)
    return row if row is not None and row.run_id == run_id else None


async def get_run(session: AsyncSession, run_id: int) -> FeedReviewRun:
    row = await session.get(FeedReviewRun, run_id)
    if row is None:
        raise RunNotFound(run_id)
    return row


async def run_title(session: AsyncSession, run_id: int) -> str:
    from vacancy_aggregator.db.models import ChatThread

    title = await session.scalar(
        select(ChatThread.title)
        .join(FeedReviewRun, FeedReviewRun.thread_id == ChatThread.id)
        .where(FeedReviewRun.id == run_id)
    )
    return str(title or "Разбор ленты")


async def get_item(session: AsyncSession, run_id: int, item_id: int) -> FeedReviewItem:
    row = await session.get(FeedReviewItem, item_id)
    if row is None or row.run_id != run_id:
        raise ItemNotFound(item_id)
    return row


async def get_item_by_id(session: AsyncSession, item_id: int) -> FeedReviewItem:
    """The queue addresses items without the run in the path (spec 054 §5)."""
    row = await session.get(FeedReviewItem, item_id)
    if row is None:
        raise ItemNotFound(item_id)
    return row


async def items(session: AsyncSession, run_id: int) -> list[FeedReviewItem]:
    return list(
        await session.scalars(
            select(FeedReviewItem)
            .where(FeedReviewItem.run_id == run_id)
            .order_by(FeedReviewItem.id)
        )
    )


async def items_in_states(
    session: AsyncSession, run_id: int, states: tuple[str, ...]
) -> list[FeedReviewItem]:
    return list(
        await session.scalars(
            select(FeedReviewItem)
            .where(FeedReviewItem.run_id == run_id, FeedReviewItem.state.in_(states))
            .order_by(FeedReviewItem.id)
        )
    )


async def actions(session: AsyncSession, item_id: int) -> list[FeedReviewAction]:
    return list(
        await session.scalars(
            select(FeedReviewAction)
            .where(FeedReviewAction.item_id == item_id)
            .order_by(FeedReviewAction.id)
        )
    )


async def actions_by_ids(session: AsyncSession, action_ids: list[int]) -> list[FeedReviewAction]:
    if not action_ids:
        return []
    return list(
        await session.scalars(select(FeedReviewAction).where(FeedReviewAction.id.in_(action_ids)))
    )


async def run_ids_for_actions(session: AsyncSession, action_ids: list[int]) -> set[int]:
    if not action_ids:
        return set()
    return set(
        await session.scalars(
            select(FeedReviewAction.run_id).where(FeedReviewAction.id.in_(action_ids))
        )
    )


async def run_ids_for_items(session: AsyncSession, item_ids: list[int]) -> set[int]:
    if not item_ids:
        return set()
    return set(
        await session.scalars(select(FeedReviewItem.run_id).where(FeedReviewItem.id.in_(item_ids)))
    )


async def item_ids_with_actions(session: AsyncSession, item_ids: list[int]) -> set[int]:
    if not item_ids:
        return set()
    return set(
        await session.scalars(
            select(FeedReviewAction.item_id)
            .where(FeedReviewAction.item_id.in_(item_ids))
            .distinct()
        )
    )


async def waiting_exists(session: AsyncSession, run_id: int) -> bool:
    return (
        await session.scalar(
            select(FeedReviewItem.id)
            .where(FeedReviewItem.run_id == run_id, FeedReviewItem.state == "waiting")
            .limit(1)
        )
    ) is not None


async def pending_action_ids(
    session: AsyncSession, item_ids: list[int], *, exclude: list[int] | None = None
) -> list[int]:
    """The pending actions of these items, one query for the bulk screen actions (spec 054 §5)."""
    if not item_ids:
        return []
    query = select(FeedReviewAction.id).where(
        FeedReviewAction.item_id.in_(item_ids),
        FeedReviewAction.status == "pending",
    )
    if exclude:
        query = query.where(FeedReviewAction.id.not_in(exclude))
    return list(await session.scalars(query.order_by(FeedReviewAction.id)))


async def pending_actions(session: AsyncSession, item_ids: list[int]) -> list[FeedReviewAction]:
    if not item_ids:
        return []
    return list(
        await session.scalars(
            select(FeedReviewAction)
            .where(
                FeedReviewAction.item_id.in_(item_ids),
                FeedReviewAction.status == "pending",
            )
            .order_by(FeedReviewAction.id)
        )
    )


async def run_actions(session: AsyncSession, run_id: int) -> list[FeedReviewAction]:
    return list(
        await session.scalars(
            select(FeedReviewAction)
            .where(FeedReviewAction.run_id == run_id)
            .order_by(FeedReviewAction.id)
        )
    )


async def heartbeat(session: AsyncSession, run: FeedReviewRun) -> None:
    run.heartbeat_at = _now()
    await session.flush()


async def status(
    session: AsyncSession,
    run: FeedReviewRun,
    value: str,
    *,
    error: str | None = None,
) -> None:
    run.status = value
    run.error = error
    if value in ("done", "stopped", "failed", "interrupted"):
        run.finished_at = _now()
    if value == "running":
        run.started_at = run.started_at or _now()
    run.heartbeat_at = _now()
    await session.flush()


async def save_snapshot(
    session: AsyncSession, run: FeedReviewRun, snapshot: Snapshot
) -> list[FeedReviewItem]:
    rows = []
    for item in snapshot.items:
        row = FeedReviewItem(
            run_id=run.id,
            position_id=item.position_id,
            target_vacancy_id=item.target.vacancy_id if item.target else None,
            target_reason=item.target.reason if item.target else "canonical",
            snapshot=item.data,
            state=item.state,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    for row in rows:
        if (row.snapshot or {}).get("skip_reason"):
            session.add(
                FeedReviewAction(
                    run_id=run.id,
                    item_id=row.id,
                    kind="note_skipped",
                    payload={"note": "Пропущено: ссылка на LinkedIn"},
                    status="pending",
                )
            )
    await session.flush()
    return rows


async def refresh_counts(session: AsyncSession, run: FeedReviewRun) -> dict[str, Any]:
    total = await session.scalar(
        select(func.count()).select_from(FeedReviewItem).where(FeedReviewItem.run_id == run.id)
    )
    rows = list(
        await session.execute(
            select(FeedReviewItem.state, FeedReviewItem.triage).where(
                FeedReviewItem.run_id == run.id
            )
        )
    )
    triaged = sum(1 for _, triage in rows if triage)
    verdicts = [str((triage or {}).get("verdict")) for _, triage in rows if triage]
    skipped = sum(1 for state, _ in rows if state == "skipped")
    errors = sum(1 for state, _ in rows if state == "error")
    # Spec 054 §4.2: «decided» is the detailed decision finished; «processed» no longer counts
    # the triage stage, whose items are still being read, and keeps errors.
    decided = sum(1 for state, _ in rows if state in ("decided", "waiting", "applied", "skipped"))
    processed = sum(
        1 for state, _ in rows if state in ("decided", "waiting", "applied", "skipped", "error")
    )
    applied = await session.scalar(
        select(func.count())
        .select_from(FeedReviewAction)
        .where(FeedReviewAction.run_id == run.id, FeedReviewAction.status == "applied")
    )
    pending = await session.scalar(
        select(func.count())
        .select_from(FeedReviewAction)
        .where(FeedReviewAction.run_id == run.id, FeedReviewAction.status == "pending")
    )
    counts = {
        "total": int(total or 0),
        "processed": processed,
        "decided": decided,
        "triaged": triaged,
        "keep": verdicts.count("keep"),
        "hide": verdicts.count("hide"),
        "junk": verdicts.count("junk"),
        "skipped": skipped,
        "errors": errors,
        "applied": int(applied or 0),
        "pending": int(pending or 0),
    }
    run.counts = counts
    await session.flush()
    return counts


async def mark_interrupted(session: AsyncSession) -> int:
    """Runs left `running` by a dead process (spec 052 §9)."""
    stale = _now() - HEARTBEAT_STALE_AFTER
    result = await session.execute(
        update(FeedReviewRun)
        .where(
            FeedReviewRun.status.in_(("queued", "running")),
            or_(
                FeedReviewRun.heartbeat_at < stale,
                and_(
                    FeedReviewRun.heartbeat_at.is_(None),
                    FeedReviewRun.created_at < stale,
                ),
            ),
        )
        .values(status="interrupted", finished_at=_now())
    )
    return rowcount(result)
