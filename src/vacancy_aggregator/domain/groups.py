"""Duplicate groups (spec §7), the user's data they share (spec 002 §3 p.8), confirmation of
auto links and remembered rejections (spec 004 §3.3, §3.4)."""

from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Application, LinkRejection, Vacancy, VacancyGroup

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


async def share(session: AsyncSession, vacancy: Vacancy, **values: Any) -> None:
    """Set the shared fields on the vacancy and, if it is in a group, on all its members."""
    for name, value in values.items():
        setattr(vacancy, name, value)
    await session.flush()
    if vacancy.group_id is not None and values:
        await session.execute(
            update(Vacancy).where(Vacancy.group_id == vacancy.group_id).values(**values)
        )


async def has_application(session: AsyncSession, vacancy: Vacancy) -> bool:
    owner = or_(
        Vacancy.id == vacancy.id,
        Vacancy.group_id == vacancy.group_id if vacancy.group_id is not None else False,
    )
    return bool(
        await session.scalar(
            select(
                select(Application.id)
                .join(Vacancy, Vacancy.id == Application.vacancy_id)
                .where(owner)
                .exists()
            )
        )
    )


async def _vacancy(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id, with_for_update=True)
    if vacancy is None:
        raise GroupError(f"вакансия {vacancy_id} не найдена")
    return vacancy


def own_shared(vacancy: Vacancy) -> dict[str, Any]:
    return {name: getattr(vacancy, name) for name in SHARED}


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


def _undo(vacancy: Vacancy) -> None:
    """Back to the vacancy's own shared data from before the auto link."""
    for name, value in (vacancy.pre_link or {}).items():
        setattr(vacancy, name, value)
    _confirm(vacancy)


async def link(
    session: AsyncSession, current_id: int, other_id: int, *, manual: bool = True
) -> VacancyGroup:
    """Link `other` to `current`; the current vacancy's group (or the current itself) wins.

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
    if current.group_id is not None and current.group_id == other.group_id:
        await session.flush()
        return await session.get_one(VacancyGroup, current.group_id)
    if await has_application(session, current) and await has_application(session, other):
        raise GroupConflict(
            "у обеих вакансий есть отклик — у группы дублей он может быть только один"
        )
    # Members of each side already share these values; the group gets the merged ones.
    shared = {
        "priority": max(
            (p for p in (current.priority, other.priority) if p is not None), default=None
        ),
        "hidden": current.hidden or other.hidden,
        "notes": merge_notes(current.notes, other.notes),
    }

    if current.group_id is None and other.group_id is None:
        group = VacancyGroup(canonical_vacancy_id=current.id)
        session.add(group)
        await session.flush()
        current.group_id = other.group_id = group.id
    elif current.group_id is not None and other.group_id is None:
        group = await session.get_one(VacancyGroup, current.group_id)
        other.group_id = group.id
    elif current.group_id is None:
        group = await session.get_one(VacancyGroup, other.group_id)
        current.group_id = group.id
    else:  # merge other's group into current's
        group = await session.get_one(VacancyGroup, current.group_id)
        old_group_id = other.group_id
        await session.execute(
            update(Vacancy).where(Vacancy.group_id == old_group_id).values(group_id=group.id)
        )
        await session.delete(await session.get_one(VacancyGroup, old_group_id))
    await session.flush()
    await share(session, current, **shared)
    return group


async def _repair(session: AsyncSession, group_id: int) -> None:
    """Dissolve groups of < 2 members; make sure canonical is a member.

    A group without unconfirmed members no longer needs the pre-link data; a vacancy left alone
    by a dissolved unconfirmed group gets its own data back (spec 004 §3.4).
    """
    members = list(
        await session.scalars(
            select(Vacancy).where(Vacancy.group_id == group_id).order_by(Vacancy.id)
        )
    )
    group = await session.get(VacancyGroup, group_id)
    if group is None:
        return
    if len(members) < 2:
        for m in members:
            m.group_id = None
            _undo(m)
        await session.delete(group)
    else:
        if group.canonical_vacancy_id not in {m.id for m in members}:
            group.canonical_vacancy_id = members[0].id
        if not any(m.link_pending for m in members):
            for m in members:
                m.pre_link = None
    await session.flush()


async def unlink(session: AsyncSession, vacancy_id: int, *, remember: bool = True) -> None:
    """Out of its group. An unconfirmed vacancy gets its own data back («Не дубль»).

    `remember`: the pairs with the remaining members are never auto-linked again (spec 004 §3.4).
    """
    vacancy = await _vacancy(session, vacancy_id)
    group_id = vacancy.group_id
    if group_id is None:
        return
    if vacancy.link_pending:
        _undo(vacancy)
    vacancy.group_id = None
    await session.flush()
    if remember:
        others = list(await session.scalars(select(Vacancy.id).where(Vacancy.group_id == group_id)))
        await _remember_rejections(session, vacancy_id, others)
    await _repair(session, group_id)


async def confirm(session: AsyncSession, vacancy_id: int) -> None:
    """An unconfirmed auto link becomes like a manual one."""
    vacancy = await _vacancy(session, vacancy_id)
    _confirm(vacancy)
    await session.flush()
    if vacancy.group_id is not None:
        await _repair(session, vacancy.group_id)


async def confirm_group(session: AsyncSession, group_id: int) -> None:
    for vacancy in await session.scalars(select(Vacancy).where(Vacancy.group_id == group_id)):
        _confirm(vacancy)
    await session.flush()


async def set_canonical(session: AsyncSession, group_id: int, vacancy_id: int) -> None:
    vacancy = await _vacancy(session, vacancy_id)
    if vacancy.group_id != group_id:
        raise GroupError(f"vacancy {vacancy_id} is not in group {group_id}")
    group = await session.get_one(VacancyGroup, group_id)
    group.canonical_vacancy_id = vacancy_id
    await session.flush()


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
