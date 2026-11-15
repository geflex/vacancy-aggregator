"""Positions (spec 006 §2): every vacancy has one; linking merges positions, unlinking takes a
vacancy out into a new one. The user's shared data (spec 002 §3 p.8) and the merged metadata
(006 §3) live on the position; confirmation of auto links and remembered rejections — spec 004
§3.3, §3.4."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Application, LinkRejection, Vacancy, VacancyGroup
from vacancy_aggregator.domain import hide_reasons, position_sync
from vacancy_aggregator.domain import merge as merging

SHARED = ("priority", "notes", "hidden")
NOTES_SEPARATOR = "\n\n---\n\n"


class GroupError(ValueError):
    pass


class GroupConflict(GroupError):
    """The vacancies cannot be linked as they are (both have an application)."""


def merge_notes(current: str, other: str) -> str:
    """The current vacancy's notes first, then the other's; empty or equal ones are not repeated."""
    if not other.strip() or current.strip() == other.strip():
        return current
    if not current.strip():
        return other
    return current.rstrip() + NOTES_SEPARATOR + other.strip()


async def position(session: AsyncSession, vacancy: Vacancy) -> VacancyGroup:
    return await session.get_one(VacancyGroup, vacancy.group_id)


def set_hidden(group: VacancyGroup, hidden: bool) -> None:
    """`hidden_at` is the moment it got hidden (spec 014 §5): kept while it stays hidden.

    Hiding drops the mark «returned» (spec 029 §4.3); showing drops the snapshot, the reasons
    stay as a hint for the next hiding. A new snapshot is taken by `ensure_snapshot`. Whatever
    the user does here, the position is no longer hidden by the collector (spec 030 §7)."""
    group.hidden_auto = False
    if not hidden:
        group.hidden_at = None
        group.hide_snapshot = None
    elif not group.hidden or group.hidden_at is None:
        group.hidden_at = datetime.now(UTC)
        group.returned_at = group.returned_changes = None
    group.hidden = hidden


async def ensure_snapshot(
    session: AsyncSession, group: VacancyGroup, *, fresh: bool = False
) -> None:
    """The employer's values of the reasons' fields for every member of a hidden position
    (spec 029 §3.3): members without one get it; `fresh` — taken anew for all."""
    if not group.hidden:
        group.hide_snapshot = None
        return
    current = {} if fresh or group.hide_snapshot is None else dict(group.hide_snapshot)
    missing = [m for m in await members(session, group.id) if str(m.id) not in current]
    if missing or group.hide_snapshot is None or fresh:
        group.hide_snapshot = current | hide_reasons.snapshot(missing, group.hide_reasons)


async def share(session: AsyncSession, vacancy: Vacancy, **values: Any) -> None:
    """Set the shared fields on the vacancy's position. `hide_reasons` (spec 029 §3.2) of a
    hidden position take a new snapshot."""
    group = await position(session, vacancy)
    was_hidden = group.hidden
    reasons = values.pop("hide_reasons", None)
    for name, value in values.items():
        if name == "hidden":
            set_hidden(group, value)
        else:
            setattr(group, name, value)
    if reasons is not None:
        group.hide_reasons = list(dict.fromkeys(reasons))
    await session.flush()
    await ensure_snapshot(session, group, fresh=reasons is not None or not was_hidden)
    await session.flush()


async def keep(session: AsyncSession, vacancy: Vacancy) -> None:
    """«Оставить»: the mark «returned» is dropped, the position stays visible (spec 029 §4.3)."""
    group = await position(session, vacancy)
    group.returned_at = group.returned_changes = None
    await session.flush()


def own_shared(group: VacancyGroup) -> dict[str, Any]:
    return {name: getattr(group, name) for name in SHARED}


async def has_application(session: AsyncSession, vacancy: Vacancy) -> bool:
    """The vacancy's position has an application (spec 002 §3 p.8)."""
    return bool(
        await session.scalar(
            select(
                select(Application.id)
                .join(Vacancy, Vacancy.id == Application.vacancy_id)
                .where(Vacancy.group_id == vacancy.group_id)
                .exists()
            )
        )
    )


async def members(session: AsyncSession, group_id: int) -> list[Vacancy]:
    return list(
        await session.scalars(
            select(Vacancy).where(Vacancy.group_id == group_id).order_by(Vacancy.id)
        )
    )


async def is_alone(session: AsyncSession, vacancy: Vacancy) -> bool:
    """The vacancy is not linked: its position has no other vacancies."""
    other = select(Vacancy.id).where(Vacancy.group_id == vacancy.group_id, Vacancy.id != vacancy.id)
    return not await session.scalar(select(other.exists()))


async def refresh(session: AsyncSession, group_id: int) -> None:
    """Recompute the position's metadata now (spec 006 §3.4), with anything else touched."""
    position_sync.touch_groups(session, group_id)
    await position_sync.apply(session)


async def refresh_of(session: AsyncSession, vacancy_id: int) -> None:
    group_id = await session.scalar(select(Vacancy.group_id).where(Vacancy.id == vacancy_id))
    if group_id is not None:
        await refresh(session, group_id)


async def refresh_stale(session: AsyncSession, limit: int | None = None) -> int:
    """Positions marked stale (after the migration); returns how many were recomputed."""
    stmt = select(VacancyGroup.id).where(VacancyGroup.merged_stale).order_by(VacancyGroup.id)
    ids = list(await session.scalars(stmt.limit(limit) if limit else stmt))
    for group_id in ids:
        await refresh(session, group_id)
    return len(ids)


async def _vacancy(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id, with_for_update=True)
    if vacancy is None:
        raise GroupError(f"вакансия {vacancy_id} не найдена")
    return vacancy


async def _forget_rejection(session: AsyncSession, a: int, b: int) -> None:
    await session.execute(
        delete(LinkRejection).where(
            or_(
                (LinkRejection.vacancy_id == a) & (LinkRejection.other_id == b),
                (LinkRejection.vacancy_id == b) & (LinkRejection.other_id == a),
            )
        )
    )


async def _remember_rejections(session: AsyncSession, vacancy_id: int, others: list[int]) -> None:
    rows = [
        row
        for other in others
        for row in (
            {"vacancy_id": vacancy_id, "other_id": other},
            {"vacancy_id": other, "other_id": vacancy_id},
        )
    ]
    if rows:
        await session.execute(insert(LinkRejection).values(rows).on_conflict_do_nothing())


def _confirm(vacancy: Vacancy) -> None:
    vacancy.link_pending, vacancy.link_score, vacancy.pre_link = False, None, None


def merge_resolutions(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Both positions' resolutions; a field resolved differently by them loses it (006 §2.1)."""
    out = dict(a)
    for key, resolution in b.items():
        if key not in out:
            out[key] = resolution
        elif out[key] != resolution:
            del out[key]
    return out


async def link(
    session: AsyncSession, current_id: int, other_id: int, *, manual: bool = True
) -> VacancyGroup:
    """Merge the other vacancy's position into the current one's.

    A manual link confirms both vacancies and forgets a rejection of the pair (spec 004 §3.4).
    """
    if current_id == other_id:
        raise GroupError("нельзя слинковать вакансию с самой собой")
    current, other = await _vacancy(session, current_id), await _vacancy(session, other_id)
    if manual:
        await _forget_rejection(session, current_id, other_id)
        for vacancy in (current, other):
            if vacancy.link_pending:
                _confirm(vacancy)
    group = await position(session, current)
    if current.group_id == other.group_id:
        await session.flush()
        await refresh(session, group.id)
        return group
    if await has_application(session, current) and await has_application(session, other):
        raise GroupConflict(
            "у обеих вакансий есть отклик — у группы дублей он может быть только один"
        )
    absorbed = await position(session, other)
    group.priority = max(
        (p for p in (group.priority, absorbed.priority) if p is not None), default=None
    )
    hidden_at = min(
        (g.hidden_at for g in (group, absorbed) if g.hidden and g.hidden_at), default=None
    )
    # Hiding reasons (spec 029): of the hidden one; both hidden — together, snapshots joined.
    hidden = [g for g in (group, absorbed) if g.hidden]
    group.hide_reasons = list(dict.fromkeys(r for g in hidden or [group] for r in g.hide_reasons))
    snapshots = [g.hide_snapshot for g in hidden if g.hide_snapshot]
    group.hide_snapshot = {k: v for s in snapshots for k, v in s.items()} if hidden else None
    group.returned_at = max((t for g in (group, absorbed) if (t := g.returned_at)), default=None)
    if group.returned_at is not None:
        group.returned_changes = [c for g in (group, absorbed) for c in g.returned_changes or []]
    group.hidden = group.hidden or absorbed.hidden
    group.hidden_at = hidden_at if group.hidden else None
    # Hidden by the collector only if no hidden one of the two was hidden by the user (030 §7).
    group.hidden_auto = bool(hidden) and all(g.hidden_auto for g in hidden)
    group.notes = merge_notes(group.notes, absorbed.notes)
    group.resolutions = merge_resolutions(group.resolutions or {}, absorbed.resolutions or {})
    await session.execute(
        update(Vacancy)
        .where(Vacancy.group_id == absorbed.id)
        .values(group_id=group.id)
        .execution_options(synchronize_session="fetch")
    )
    await session.flush()
    await session.delete(absorbed)
    await session.flush()
    await ensure_snapshot(session, group)
    await refresh(session, group.id)
    return group


async def _repair(session: AsyncSession, group_id: int) -> None:
    """A position without vacancies is deleted; one left alone drops its resolutions and gets
    its own data back if it was linked unconfirmed (spec 004 §3.4); canonical is a member."""
    group = await session.get(VacancyGroup, group_id)
    if group is None:
        return
    vacancies = await members(session, group_id)
    if not vacancies:
        await session.delete(group)
        await session.flush()
        return
    if group.canonical_vacancy_id not in {m.id for m in vacancies}:
        group.canonical_vacancy_id = vacancies[0].id
    if len(vacancies) == 1:
        (alone,) = vacancies
        for name, value in (alone.pre_link or {}).items():
            if name == "hidden":
                set_hidden(group, value)
            else:
                setattr(group, name, value)
        _confirm(alone)
        group.resolutions = {}
        await ensure_snapshot(session, group)
    elif not any(m.link_pending for m in vacancies):
        for m in vacancies:
            m.pre_link = None
    await session.flush()
    await refresh(session, group_id)


def _differs(a: Any, b: Any) -> bool:
    return merging.is_empty(a) != merging.is_empty(b) or (
        not merging.is_empty(a) and merging.normalized(a) != merging.normalized(b)
    )


async def unlink(
    session: AsyncSession, vacancy_id: int, *, remember: bool = True, keep_values: bool = False
) -> None:
    """Out of its position into a new one with a copy of the shared data; an unconfirmed
    vacancy gets its own data from before the auto link instead («Не дубль»).

    `remember`: the pairs with the remaining members are never auto-linked again (spec 004 §3.4).
    `keep_values`: resolved fields of the position that differ from the vacancy's values become
    its manual overrides (spec 006 §2.1).
    """
    vacancy = await _vacancy(session, vacancy_id)
    old = await position(session, vacancy)
    others = [m.id for m in await members(session, old.id) if m.id != vacancy_id]
    if not others:
        return
    shared = own_shared(old)
    if vacancy.link_pending:
        shared |= vacancy.pre_link or {}
    elif keep_values and old.resolutions:
        effective = {**vacancy.source_metadata, **vacancy.manual_metadata}
        manual = dict(vacancy.manual_metadata)
        for key in old.resolutions:
            value = merging.value_of(old.merged, key)
            if not _differs(value, merging.value_of(effective, key)):
                continue
            if key == merging.SALARY:
                for k in merging.SALARY_KEYS:
                    manual[k] = (value or {}).get(k)
            else:
                manual[key] = value
        vacancy.manual_metadata = manual
    _confirm(vacancy)
    hidden = shared.pop("hidden", False)
    new = VacancyGroup(
        canonical=vacancy,
        hidden=old.hidden,
        hidden_at=old.hidden_at,
        hide_reasons=list(old.hide_reasons),
        hide_snapshot=old.hide_snapshot,
        **shared,
    )
    set_hidden(new, hidden)
    new.hidden_auto = hidden and old.hidden_auto  # split off, not hidden by the user
    session.add(new)
    vacancy.group = new
    await session.flush()
    if new.hide_snapshot is not None:  # only its own vacancy's values
        new.hide_snapshot = {k: v for k, v in new.hide_snapshot.items() if k == str(vacancy.id)}
    await ensure_snapshot(session, new)
    if remember:
        await _remember_rejections(session, vacancy_id, others)
    await refresh(session, new.id)
    await _repair(session, old.id)


async def confirm(session: AsyncSession, vacancy_id: int) -> None:
    """An unconfirmed auto link becomes like a manual one."""
    vacancy = await _vacancy(session, vacancy_id)
    _confirm(vacancy)
    await session.flush()
    await _repair(session, vacancy.group_id)


async def confirm_group(session: AsyncSession, group_id: int) -> None:
    for vacancy in await members(session, group_id):
        _confirm(vacancy)
    await session.flush()
    await refresh(session, group_id)


async def set_canonical(session: AsyncSession, group_id: int, vacancy_id: int) -> None:
    vacancy = await _vacancy(session, vacancy_id)
    if vacancy.group_id != group_id:
        raise GroupError(f"vacancy {vacancy_id} is not in group {group_id}")
    group = await session.get_one(VacancyGroup, group_id)
    group.canonical_vacancy_id = vacancy_id
    await session.flush()
    await refresh(session, group_id)


async def repair_groups(session: AsyncSession, group_ids: set[int]) -> None:
    for group_id in group_ids:
        await _repair(session, group_id)


async def group_sizes(session: AsyncSession, group_ids: set[int]) -> dict[int, int]:
    if not group_ids:
        return {}
    rows = await session.execute(
        select(Vacancy.group_id, func.count())
        .where(Vacancy.group_id.in_(group_ids))
        .group_by(Vacancy.group_id)
    )
    return dict(rows.all())
