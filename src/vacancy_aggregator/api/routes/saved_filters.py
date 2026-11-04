"""Saved filter sets of the feed (spec §8.2, B58)."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from vacancy_aggregator.api.deps import SessionDep
from vacancy_aggregator.api.schemas import SavedFilterIn, SavedFilterOut, SavedFilterPatch
from vacancy_aggregator.db.models import SavedFilter

router = APIRouter(prefix="/saved-filters", tags=["saved-filters"])


async def _check_name(session: SessionDep, name: str, own_id: int | None = None) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "имя набора не задано")
    taken = await session.scalar(
        select(SavedFilter.id).where(func.lower(SavedFilter.name) == name.lower())
    )
    if taken is not None and taken != own_id:
        raise HTTPException(409, f"набор «{name}» уже есть")
    return name


async def _get(session: SessionDep, filter_id: int) -> SavedFilter:
    item = await session.get(SavedFilter, filter_id)
    if item is None:
        raise HTTPException(404, "набор не найден")
    return item


@router.get("", response_model=list[SavedFilterOut])
async def list_saved_filters(session: SessionDep) -> list[SavedFilter]:
    rows = await session.scalars(select(SavedFilter).order_by(func.lower(SavedFilter.name)))
    return list(rows)


@router.post("", response_model=SavedFilterOut, status_code=201)
async def create_saved_filter(session: SessionDep, body: SavedFilterIn) -> SavedFilter:
    item = SavedFilter(name=await _check_name(session, body.name), query=body.query)
    session.add(item)
    await session.flush()
    await session.refresh(item)
    return item


@router.patch("/{filter_id}", response_model=SavedFilterOut)
async def update_saved_filter(
    session: SessionDep, filter_id: int, body: SavedFilterPatch
) -> SavedFilter:
    item = await _get(session, filter_id)
    if body.name is not None:
        item.name = await _check_name(session, body.name, own_id=item.id)
    if body.query is not None:
        item.query = body.query
    item.updated_at = func.now()
    await session.flush()
    await session.refresh(item)
    return item


@router.delete("/{filter_id}", status_code=204)
async def delete_saved_filter(session: SessionDep, filter_id: int) -> None:
    await session.delete(await _get(session, filter_id))
