"""Proposed actions of a feed review and applying them (spec 052 §8)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import (
    Application,
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
    Vacancy,
)
from vacancy_aggregator.domain import groups, metadata_fill
from vacancy_aggregator.domain.cv_library import release
from vacancy_aggregator.domain.deletion import delete_vacancies, released_by
from vacancy_aggregator.feed_review import marks
from vacancy_aggregator.places import PlaceRegistry
from vacancy_aggregator.skills import Registry
from vacancy_aggregator.specializations import SpecializationRegistry

ACTION_KINDS = ("hide", "priority", "note", "delete", "metadata", "note_skipped")


class ActionError(Exception):
    """The action cannot be applied as proposed."""


@dataclass(frozen=True)
class Deps:
    registry: Registry
    specializations: SpecializationRegistry
    places: PlaceRegistry


@dataclass
class ApplyResult:
    action_id: int
    status: str
    error: str | None = None
    paths: list[str] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(UTC)


def _merge(current: str, note: str | None) -> str:
    return groups.merge_notes(current, note or "") if note else current


async def _target(session: AsyncSession, item: FeedReviewItem) -> Vacancy | None:
    if item.target_vacancy_id is None:
        return None
    return await session.get(Vacancy, item.target_vacancy_id)


async def before_values(session: AsyncSession, item: FeedReviewItem) -> dict[str, Any]:
    vacancy = await _target(session, item)
    if vacancy is None:
        return {}
    group = await groups.position(session, vacancy)
    return {
        "hidden": group.hidden,
        "priority": group.priority,
        "notes": group.notes,
        "hide_reasons": list(group.hide_reasons or []),
        "metadata": {
            field: vacancy.source_metadata.get(field)
            for field in (item.decision or {}).get("metadata_fields", [])
        }
        if vacancy.source_metadata
        else {},
    }


async def propose(
    session: AsyncSession,
    item: FeedReviewItem,
    kind: str,
    payload: dict[str, Any],
    *,
    auto: bool = False,
) -> FeedReviewAction:
    """One action of a kind per item: a repeated proposal replaces the pending one."""
    if kind not in ACTION_KINDS:
        raise ActionError(f"неизвестное действие {kind!r}")
    existing = list(
        await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.item_id == item.id,
                FeedReviewAction.kind == kind,
                FeedReviewAction.status == "pending",
            )
        )
    )
    for row in existing:
        row.status = "rejected"
    action = FeedReviewAction(
        run_id=item.run_id,
        item_id=item.id,
        kind=kind,
        payload=payload,
        before=await before_values(session, item),
        status="pending",
        auto=auto,
    )
    session.add(action)
    await session.flush()
    return action


async def _stale(session: AsyncSession, action: FeedReviewAction, item: FeedReviewItem) -> bool:
    vacancy = await _target(session, item)
    if vacancy is None:
        return True
    group = await groups.position(session, vacancy)
    before = action.before or {}
    if action.kind == "hide":
        return group.hidden and not before.get("hidden")
    if action.kind == "delete":
        return bool(
            await session.scalar(
                select(Application.id)
                .join(Vacancy, Vacancy.id == Application.vacancy_id)
                .where(Vacancy.group_id == group.id)
                .limit(1)
            )
        )
    if action.kind == "priority":
        return group.priority != before.get("priority")
    if action.kind == "note":
        return group.notes != before.get("notes")
    if action.kind == "metadata":
        values = action.payload.get("values") or {}
        manual = vacancy.manual_metadata or {}
        current = vacancy.source_metadata or {}
        for field_name, value in (before.get("metadata") or {}).items():
            if field_name in manual or current.get(field_name) != value:
                return True
        return not values
    return False


async def apply_one(session: AsyncSession, action: FeedReviewAction, deps: Deps) -> ApplyResult:
    """Apply the action; idempotent, stale or failed results are recorded, not raised."""
    if action.status == "applied":
        return ApplyResult(action.id, "applied")
    if action.status != "pending":
        return ApplyResult(action.id, action.status, action.error)
    item = await session.get_one(FeedReviewItem, action.item_id)
    if await _stale(session, action, item):
        action.status, action.error = "stale", "данные изменились после предложения"
        await session.flush()
        return ApplyResult(action.id, "stale", action.error)
    vacancy = await _target(session, item)
    if vacancy is None:
        action.status, action.error = "stale", "вакансия цели больше не существует"
        await session.flush()
        return ApplyResult(action.id, "stale", action.error)
    payload = action.payload or {}
    paths: list[str] = []
    try:
        if action.kind == "hide":
            await groups.share(
                session,
                vacancy,
                hidden=True,
                hide_reasons=payload.get("hide_reasons") or [],
            )
        elif action.kind == "priority":
            await groups.share(session, vacancy, priority=int(payload["priority"]))
        elif action.kind in ("note", "note_skipped"):
            group = await groups.position(session, vacancy)
            await groups.share(
                session,
                vacancy,
                notes=_merge(group.notes, payload.get("note") or payload.get("text")),
            )
        elif action.kind == "delete":
            if payload.get("whole_group"):
                ids = list(
                    await session.scalars(
                        select(Vacancy.id).where(Vacancy.group_id == vacancy.group_id)
                    )
                )
            else:
                ids = [vacancy.id]
            released = await released_by(session, ids)
            await delete_vacancies(session, ids, exclude=bool(payload.get("exclude", True)))
            paths = await release(session, released)
        elif action.kind == "metadata":
            await metadata_fill.apply(
                session,
                vacancy,
                payload.get("values") or {},
                registry=deps.registry,
                specializations=deps.specializations,
                places=deps.places,
            )
        else:
            raise ActionError(f"неизвестное действие {action.kind!r}")
    except Exception as exc:
        action.status, action.error = "failed", str(exc) or exc.__class__.__name__
        await session.flush()
        return ApplyResult(action.id, "failed", action.error)
    action.status, action.error, action.applied_at = "applied", None, _now()
    await session.flush()
    pending = await session.scalar(
        select(FeedReviewAction.id)
        .where(FeedReviewAction.item_id == item.id, FeedReviewAction.status == "pending")
        .limit(1)
    )
    if not pending and item.state not in ("waiting", "skipped", "error"):
        item.state = "applied"
        await session.flush()
    await maybe_mark(session, item)
    return ApplyResult(action.id, "applied", paths=paths)


async def apply_batch(
    session: AsyncSession, run: FeedReviewRun, action_ids: list[int], deps: Deps
) -> list[ApplyResult]:
    rows = list(
        await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.run_id == run.id, FeedReviewAction.id.in_(action_ids)
            )
        )
    )
    return [await apply_one(session, row, deps) for row in rows]


async def reject(session: AsyncSession, run: FeedReviewRun, action_ids: list[int]) -> int:
    rows = list(
        await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.run_id == run.id,
                FeedReviewAction.id.in_(action_ids),
                FeedReviewAction.status == "pending",
            )
        )
    )
    for row in rows:
        row.status = "rejected"
    await session.flush()
    for row in rows:
        item = await session.get_one(FeedReviewItem, row.item_id)
        await maybe_mark(session, item)
    return len(rows)


async def apply_many(session: AsyncSession, action_ids: list[int], deps: Deps) -> list[ApplyResult]:
    """Apply the actions of any runs (spec 054 §5): grouped per run, one result per action."""
    if not action_ids:
        return []
    rows = list(
        await session.scalars(
            select(FeedReviewAction)
            .where(FeedReviewAction.id.in_(action_ids))
            .order_by(FeedReviewAction.id)
        )
    )
    results: list[ApplyResult] = []
    run_ids = list(dict.fromkeys(row.run_id for row in rows))
    for run_id in run_ids:
        run = await session.get(FeedReviewRun, run_id)
        if run is None:
            continue
        results.extend(
            await apply_batch(session, run, [row.id for row in rows if row.run_id == run_id], deps)
        )
    return results


async def reject_many(session: AsyncSession, action_ids: list[int]) -> int:
    """Reject pending actions of any runs (spec 054 §5)."""
    if not action_ids:
        return 0
    rows = list(
        await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.id.in_(action_ids),
                FeedReviewAction.status == "pending",
            )
        )
    )
    for row in rows:
        row.status = "rejected"
    await session.flush()
    for row in rows:
        await maybe_mark(session, await session.get_one(FeedReviewItem, row.item_id))
    return len(rows)


async def reject_item(session: AsyncSession, item: FeedReviewItem) -> int:
    """Reject every pending action of the item («Отклонить» on the card)."""
    return await reject_many(
        session,
        list(
            await session.scalars(
                select(FeedReviewAction.id).where(
                    FeedReviewAction.item_id == item.id,
                    FeedReviewAction.status == "pending",
                )
            )
        ),
    )


async def restore_item(session: AsyncSession, item: FeedReviewItem) -> None:
    """Bring a rejected or skipped item back to the queue (spec 054 §3.4, «Вернуть в ожидающие»)."""
    if item.state in ("applied", "waiting"):
        raise ActionError("пункт нельзя вернуть в ожидающие")
    for action in await session.scalars(
        select(FeedReviewAction).where(
            FeedReviewAction.item_id == item.id, FeedReviewAction.status == "rejected"
        )
    ):
        action.status = "pending"
    item.state = "decided"
    item.waiting_for = item.waiting_ref = None
    item.error = None
    await session.flush()


async def undo(session: AsyncSession, action: FeedReviewAction, deps: Deps) -> ApplyResult:
    """The reverse of an applied action; deletion cannot be undone (spec §8.2)."""
    if action.status != "applied":
        return ApplyResult(action.id, action.status, "отменить можно только применённое")
    if action.kind == "delete":
        return ApplyResult(action.id, "applied", "удаление нельзя отменить")
    item = await session.get_one(FeedReviewItem, action.item_id)
    vacancy = await _target(session, item)
    if vacancy is None:
        return ApplyResult(action.id, "stale", "вакансия цели больше не существует")
    before = action.before or {}
    if action.kind == "hide":
        await groups.share(session, vacancy, hidden=False)
    elif action.kind == "priority":
        await groups.share(session, vacancy, priority=before.get("priority"))
    elif action.kind in ("note", "note_skipped"):
        await groups.share(session, vacancy, notes=before.get("notes") or "")
    elif action.kind == "metadata":
        for field_name in action.payload.get("values") or {}:
            try:
                await metadata_fill.reset(session, vacancy, field_name, places=deps.places)
            except Exception:
                continue
    action.status = "rejected"
    if item.state == "applied":
        item.state = "decided"
    await session.flush()
    return ApplyResult(action.id, "rejected")


async def maybe_mark(session: AsyncSession, item: FeedReviewItem) -> None:
    """A position is reviewed when nothing of it waits and it has no error or pause (§3.9)."""
    pending = await session.scalar(
        select(FeedReviewAction.id)
        .where(FeedReviewAction.item_id == item.id, FeedReviewAction.status == "pending")
        .limit(1)
    )
    if pending or item.state in ("error", "waiting", "new", "triaged", "deciding"):
        return
    await marks.mark(session, item.position_id, item.run_id)


async def finish(session: AsyncSession, run: FeedReviewRun) -> None:
    pending = list(
        await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.run_id == run.id, FeedReviewAction.status == "pending"
            )
        )
    )
    for row in pending:
        row.status = "rejected"
    for item in await session.scalars(
        select(FeedReviewItem).where(FeedReviewItem.run_id == run.id)
    ):
        if item.state not in ("error", "waiting"):
            await marks.mark(session, item.position_id, run.id)
            if item.state != "skipped":
                item.state = "applied"
    await session.flush()
