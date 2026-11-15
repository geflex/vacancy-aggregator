"""Positions: comparing vacancies, resolving metadata conflicts, the confirmation queue
(spec 006 §3.3, §4)."""

from typing import Annotated

from fastapi import APIRouter, Query

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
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
from vacancy_aggregator.domain import merge as merging
from vacancy_aggregator.domain import positions as domain
from vacancy_aggregator.fields import FIELDS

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


@router.get("/compare", response_model=CompareOut)
async def compare(session: SessionDep, ids: Annotated[list[int], Query()]) -> CompareOut:
    """`ids`: two (or more) vacancies; the first one is "current": linking keeps its position."""
    found = await domain.compare(session, ids)
    merged, positions, vacancies = found.merged, found.positions, found.vacancies
    same = len(positions) == 1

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
    sources = found.sources
    canonical = {p.canonical_vacancy_id for p in positions}
    similarity = found.similarity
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
        similarity=round(similarity, 4) if similarity is not None else None,
    )


@router.put("/groups/{group_id}/resolutions/{field}", status_code=204)
async def resolve(
    session: SessionDep, store: SkillStoreDep, group_id: int, field: str, body: ResolutionIn
) -> None:
    """Resolve a field of the position: take a vacancy's value or set one (spec 006 §3.3)."""
    await domain.resolve(session, group_id, field, body.from_, body.value, store.load())


@router.delete("/groups/{group_id}/resolutions/{field}", status_code=204)
async def unresolve(session: SessionDep, group_id: int, field: str) -> None:
    """Back to the automatic merge (spec 006 §3.3)."""
    await domain.unresolve(session, group_id, field)


@router.post("/groups/{group_id}/resolutions", status_code=204)
async def resolve_all(session: SessionDep, group_id: int, body: ResolveAllIn) -> None:
    """«Принять всё слева / справа»: every conflicting field takes this vacancy's value."""
    await domain.resolve_all(session, group_id, body.from_)


@router.get("/groups/pending/next", response_model=PendingNext | None)
async def next_pending(session: SessionDep, after: int = 0) -> PendingNext | None:
    """The next position with unconfirmed vacancies (spec 006 §4, the confirmation queue)."""
    found = await domain.next_pending(session, after)
    if found is None:
        return None
    group_id, anchor_id, pending_id = found
    return PendingNext(group_id=group_id, ids=[anchor_id, pending_id])
