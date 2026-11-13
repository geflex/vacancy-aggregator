"""Positions: comparing vacancies, resolving metadata conflicts, the confirmation queue
(spec 006 §3.3, §4)."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.api.deps import SessionDep
from vacancy_aggregator.api.schemas import (
    CompareField,
    CompareOut,
    ComparePreview,
    CompareVacancy,
    CompareValue,
    PendingNext,
    ResolutionIn,
    ResolveAllIn,
)
from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups
from vacancy_aggregator.domain import merge as merging
from vacancy_aggregator.domain.fields import (
    FIELDS,
    OVERRIDABLE_COLUMNS,
    InvalidFieldValue,
    is_valid_field_name,
    validate_value,
)

router = APIRouter(tags=["positions"])

# Fields in the order of the card (spec §5.2); the salary fields are one row.
_ORDER = [merging.SALARY if k in merging.SALARY_KEYS else k for k in FIELDS]
_ORDER = list(dict.fromkeys(_ORDER))


def _label(key: str) -> tuple[str, str]:
    if key == merging.SALARY:
        return "Зарплата", "salary"
    spec = FIELDS.get(key)
    return (spec.label, spec.type) if spec else (key, "extra")


def _sort_key(key: str) -> tuple[int, str]:
    return (_ORDER.index(key), "") if key in _ORDER else (len(_ORDER), key)


async def _load(session: AsyncSession, vacancy_id: int) -> Vacancy:
    vacancy = await session.get(Vacancy, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, f"вакансия {vacancy_id} не найдена")
    return vacancy


@router.get("/compare", response_model=CompareOut)
async def compare(session: SessionDep, ids: Annotated[list[int], Query()]) -> CompareOut:
    """`ids`: two (or more) vacancies; the first one is "current": linking keeps its position."""
    requested = list(dict.fromkeys(ids))
    if len(requested) < 2:
        raise HTTPException(422, "нужны две вакансии")
    chosen = [await _load(session, i) for i in requested]
    group_ids = list(dict.fromkeys(v.group_id for v in chosen))
    positions = [await session.get_one(VacancyGroup, g) for g in group_ids]
    vacancies: list[Vacancy] = list(chosen)
    for group_id in group_ids:
        vacancies += [m for m in await groups.members(session, group_id) if m.id not in requested]
    resolutions: dict[str, Any] = {}
    for position in positions:
        resolutions = groups.merge_resolutions(resolutions, position.resolutions or {})
    same = len(positions) == 1
    # Linking or confirming makes both sides confirmed (spec 004 §3.4, 006 §4): the preview
    # merges them as such, or an unconfirmed side's values would not be compared at all.
    members = [
        merging.member_of(v)
        if v.id not in requested
        else merging.Member(v.id, v.source_metadata, v.manual_metadata, v.metadata_origin)
        for v in vacancies
    ]
    merged = merging.merge(members, positions[0].canonical_vacancy_id, resolutions)

    fields = []
    for key in sorted(merged.fields, key=_sort_key):
        f = merged.fields[key]
        label, type_ = _label(key)
        fields.append(
            CompareField(
                key=key,
                label=label,
                type=type_,
                status=f.status,
                value=f.value,
                resolution=f.resolution,
                values={i: CompareValue(value=v, tier=t) for i, (v, t) in f.values.items()},
            )
        )
    statuses = [f.status for f in merged.fields.values()]
    sources = {s.id: s for s in await session.scalars(select(Source))}
    canonical = {p.canonical_vacancy_id for p in positions}
    similarity = await session.scalar(
        select(func.similarity(chosen[0].similarity_text, chosen[1].similarity_text))
    )
    return CompareOut(
        same_position=same,
        group_id=positions[0].id if same else None,
        vacancies=[
            CompareVacancy(
                id=v.id,
                group_id=v.group_id,
                source_id=v.source_id,
                source_name=sources[v.source_id].name,
                platform=sources[v.source_id].platform,
                url=v.url,
                published_at=v.published_at,
                is_archived=v.is_archived,
                is_canonical=v.id in canonical,
                link_pending=v.link_pending,
                link_score=v.link_score,
                title=v.effective_title,
                platform_title=v.title,
                description_text=v.effective_description,
                platform_description_text=v.description_text
                if "description_text" in v.manual_metadata
                else None,
                manual_metadata=v.manual_metadata,
                metadata_origin=v.metadata_origin,
            )
            for v in vacancies
        ],
        fields=fields,
        preview=ComparePreview(
            filled=statuses.count("filled"),
            union=statuses.count("union"),
            conflicts=statuses.count("conflict"),
        ),
        similarity=round(float(similarity), 4) if similarity is not None else None,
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
        raise HTTPException(404, "позиция не найдена")
    return position


@router.put("/groups/{group_id}/resolutions/{field}", status_code=204)
async def resolve(session: SessionDep, group_id: int, field: str, body: ResolutionIn) -> None:
    """Resolve a field of the position: take a vacancy's value or set one (spec 006 §3.3)."""
    position = await _position(session, group_id)
    if field in OVERRIDABLE_COLUMNS or field in merging.SALARY_KEYS:
        raise HTTPException(422, f"поле {field!r} не разрешается у позиции")
    if field != merging.SALARY and not is_valid_field_name(field):
        raise HTTPException(422, f"invalid field name {field!r}")
    if body.from_ is not None:
        member = await session.get(Vacancy, body.from_)
        if member is None or member.group_id != group_id:
            raise HTTPException(422, f"вакансия {body.from_} не из этой позиции")
        resolution: dict[str, Any] = {"from": body.from_}
    else:
        try:
            resolution = {"value": _validated(field, body.value)}
        except InvalidFieldValue as exc:
            raise HTTPException(422, str(exc)) from exc
    position.resolutions = {**position.resolutions, field: resolution}
    await groups.refresh(session, group_id)


@router.delete("/groups/{group_id}/resolutions/{field}", status_code=204)
async def unresolve(session: SessionDep, group_id: int, field: str) -> None:
    """Back to the automatic merge (spec 006 §3.3)."""
    position = await _position(session, group_id)
    position.resolutions = {k: r for k, r in position.resolutions.items() if k != field}
    await groups.refresh(session, group_id)


@router.post("/groups/{group_id}/resolutions", status_code=204)
async def resolve_all(session: SessionDep, group_id: int, body: ResolveAllIn) -> None:
    """«Принять всё слева / справа»: every conflicting field takes this vacancy's value."""
    position = await _position(session, group_id)
    member = await session.get(Vacancy, body.from_)
    if member is None or member.group_id != group_id:
        raise HTTPException(422, f"вакансия {body.from_} не из этой позиции")
    await groups.refresh(session, group_id)  # the conflicts as they are now
    position.resolutions = {
        **position.resolutions,
        **{key: {"from": body.from_} for key in position.conflicts},
    }
    await groups.refresh(session, group_id)


@router.get("/groups/pending/next", response_model=PendingNext | None)
async def next_pending(session: SessionDep, after: int = 0) -> PendingNext | None:
    """The next position with unconfirmed vacancies (spec 006 §4, the confirmation queue)."""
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
    return PendingNext(group_id=group_id, ids=[anchor.id, pending.id])
