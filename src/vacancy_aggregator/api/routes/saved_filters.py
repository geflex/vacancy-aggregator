"""Saved filter sets of the feed (spec §8.2, B58)."""

from fastapi import APIRouter

from vacancy_aggregator.api.deps import SessionDep
from vacancy_aggregator.api.schemas import SavedFilterIn, SavedFilterOut, SavedFilterPatch
from vacancy_aggregator.db.models import SavedFilter
from vacancy_aggregator.domain import saved_filters

router = APIRouter(prefix="/saved-filters", tags=["saved-filters"])


@router.get("", response_model=list[SavedFilterOut])
async def list_saved_filters(session: SessionDep) -> list[SavedFilter]:
    return await saved_filters.all_filters(session)


@router.post("", response_model=SavedFilterOut, status_code=201)
async def create_saved_filter(session: SessionDep, body: SavedFilterIn) -> SavedFilter:
    return await saved_filters.create(session, body.name, body.query)


@router.patch("/{filter_id}", response_model=SavedFilterOut)
async def update_saved_filter(
    session: SessionDep, filter_id: int, body: SavedFilterPatch
) -> SavedFilter:
    return await saved_filters.update(session, filter_id, body.name, body.query)


@router.delete("/{filter_id}", status_code=204)
async def delete_saved_filter(session: SessionDep, filter_id: int) -> None:
    await saved_filters.delete(session, filter_id)
