"""Positions: comparing vacancies, resolving metadata conflicts, the confirmation queue
(spec 006 §3.3, §4)."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups
from vacancy_aggregator.domain import merge as merging
from vacancy_aggregator.domain.errors import Invalid, NotFound
from vacancy_aggregator.domain.source_metadata import canonical_manual_skills
from vacancy_aggregator.fields import (
    OVERRIDABLE_COLUMNS,
    InvalidFieldValue,
    is_valid_field_name,
    validate_value,
)
from vacancy_aggregator.skills.registry import Registry


async def _load(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id)
    if vacancy is None:
        raise NotFound(f"вакансия {vacancy_id} не найдена")
    return vacancy


@dataclass
class Comparison:
    requested: list[int]
    chosen: list[Vacancy]
    positions: list[VacancyGroup]
    # The chosen vacancies, then the other members of their positions.
    vacancies: list[Vacancy]
    merged: merging.Merged
    sources: dict[str, Source]
    similarity: float | None


async def compare(session: AsyncSession, ids: list[int]) -> Comparison:
    """`ids`: two (or more) vacancies; the first one is "current": linking keeps its position."""
    requested = list(dict.fromkeys(ids))
    if len(requested) < 2:
        raise Invalid("нужны две вакансии")
    chosen = [await _load(session, i) for i in requested]
    group_ids = list(dict.fromkeys(v.group_id for v in chosen))
    positions = [await session.get_one(VacancyGroup, g) for g in group_ids]
    vacancies: list[Vacancy] = list(chosen)
    for group_id in group_ids:
        vacancies += [m for m in await groups.members(session, group_id) if m.id not in requested]
    resolutions: dict[str, Any] = {}
    for position in positions:
        resolutions = groups.merge_resolutions(resolutions, position.resolutions or {})
    # Linking or confirming makes both sides confirmed (spec 004 §3.4, 006 §4): the preview
    # merges them as such, or an unconfirmed side's values would not be compared at all.
    members = [
        merging.member_of(v)
        if v.id not in requested
        else merging.Member(v.id, v.source_metadata, v.manual_metadata, v.metadata_origin)
        for v in vacancies
    ]
    merged = merging.merge(members, positions[0].canonical_vacancy_id, resolutions)
    sources = {s.id: s for s in await session.scalars(select(Source))}
    similarity = await session.scalar(
        select(func.similarity(chosen[0].similarity_text, chosen[1].similarity_text))
    )
    return Comparison(
        requested=requested,
        chosen=chosen,
        positions=positions,
        vacancies=vacancies,
        merged=merged,
        sources=sources,
        similarity=float(similarity) if similarity is not None else None,
    )


def _validated(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key == merging.SALARY:
        if not isinstance(value, dict) or not set(value) <= set(merging.SALARY_KEYS):
            raise InvalidFieldValue(f"salary: expected an object of {merging.SALARY_KEYS}")
        return {k: validate_value(k, v) for k, v in value.items() if v is not None}
    return validate_value(key, value)


async def _position(session: AsyncSession, group_id: int) -> VacancyGroup:
    position = await session.get(VacancyGroup, group_id, with_for_update=True)
    if position is None:
        raise NotFound("позиция не найдена")
    return position


async def _check_member(session: AsyncSession, group_id: int, vacancy_id: int) -> None:
    member = await session.get(Vacancy, vacancy_id)
    if member is None or member.group_id != group_id:
        raise Invalid(f"вакансия {vacancy_id} не из этой позиции")


async def resolve(
    session: AsyncSession,
    group_id: int,
    field: str,
    from_: int | None,
    value: Any,
    registry: Registry | None = None,
) -> None:
    """Resolve a field of the position: take a vacancy's value or set one (spec 006 §3.3)."""
    position = await _position(session, group_id)
    if field in OVERRIDABLE_COLUMNS or field in merging.SALARY_KEYS:
        raise Invalid(f"поле {field!r} не разрешается у позиции")
    if field != merging.SALARY and not is_valid_field_name(field):
        raise Invalid(f"invalid field name {field!r}")
    if from_ is not None:
        await _check_member(session, group_id, from_)
        resolution: dict[str, Any] = {"from": from_}
    else:
        try:
            resolution = {"value": _validated(field, value)}
        except InvalidFieldValue as exc:
            raise Invalid(str(exc)) from exc
        if field == "skills":  # canonical names only (spec 007 §3.2, 011 §6.8)
            resolution["value"] = canonical_manual_skills(resolution["value"], registry)
    position.resolutions = {**position.resolutions, field: resolution}
    await groups.refresh(session, group_id)


async def unresolve(session: AsyncSession, group_id: int, field: str) -> None:
    """Back to the automatic merge (spec 006 §3.3)."""
    position = await _position(session, group_id)
    position.resolutions = {k: r for k, r in position.resolutions.items() if k != field}
    await groups.refresh(session, group_id)


async def resolve_all(session: AsyncSession, group_id: int, from_: int) -> None:
    """«Принять всё слева / справа»: every conflicting field takes this vacancy's value."""
    position = await _position(session, group_id)
    await _check_member(session, group_id, from_)
    await groups.refresh(session, group_id)  # the conflicts as they are now
    position.resolutions = {
        **position.resolutions,
        **{key: {"from": from_} for key in position.conflicts},
    }
    await groups.refresh(session, group_id)


async def next_pending(session: AsyncSession, after: int = 0) -> tuple[int, int, int] | None:
    """The next position with unconfirmed vacancies (spec 006 §4, the confirmation queue):
    `(group_id, anchor_id, pending_id)`."""
    group_id = await session.scalar(
        select(Vacancy.group_id)
        .where(Vacancy.link_pending, Vacancy.group_id > after)
        .order_by(Vacancy.group_id)
        .limit(1)
    )
    if group_id is None:
        return None
    position = await session.get_one(VacancyGroup, group_id)
    vacancies = await groups.members(session, group_id)
    pending = next(v for v in vacancies if v.link_pending)
    confirmed = [v for v in vacancies if not v.link_pending]
    anchor = next((v for v in confirmed if v.id == position.canonical_vacancy_id), None)
    anchor = anchor or (confirmed[0] if confirmed else next(v for v in vacancies if v != pending))
    return group_id, anchor.id, pending.id
