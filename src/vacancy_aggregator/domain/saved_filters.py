"""Saved filter sets of the feed (spec 001 §8.2, B58)."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import SavedFilter
from vacancy_aggregator.domain.errors import Conflict, Invalid, NotFound


async def _check_name(session: AsyncSession, name: str, own_id: int | None = None) -> str:
    name = name.strip()
    if not name:
        raise Invalid("имя набора не задано")
    taken = await session.scalar(
        select(SavedFilter.id).where(func.lower(SavedFilter.name) == name.lower())
    )
    if taken is not None and taken != own_id:
        raise Conflict(f"набор «{name}» уже есть")
    return name


async def get(session: AsyncSession, filter_id: int) -> SavedFilter:
    item = await session.get(SavedFilter, filter_id)
    if item is None:
        raise NotFound("набор не найден")
    return item


async def all_filters(session: AsyncSession) -> list[SavedFilter]:
    return list(await session.scalars(select(SavedFilter).order_by(func.lower(SavedFilter.name))))


async def create(session: AsyncSession, name: str, query: str) -> SavedFilter:
    item = SavedFilter(name=await _check_name(session, name), query=query)
    session.add(item)
    await session.flush()
    await session.refresh(item)
    return item


async def update(
    session: AsyncSession,
    filter_id: int,
    name: str | None = None,
    query: str | None = None,
) -> SavedFilter:
    item = await get(session, filter_id)
    if name is not None:
        item.name = await _check_name(session, name, own_id=item.id)
    if query is not None:
        item.query = query
    item.updated_at = func.now()
    await session.flush()
    await session.refresh(item)
    return item


async def delete(session: AsyncSession, filter_id: int) -> None:
    await session.delete(await get(session, filter_id))
