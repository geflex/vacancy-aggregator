"""Positions kept in step with their vacancies without flush hooks (spec 027 §2)."""

import pytest
from sqlalchemy import func, select

from vacancy_aggregator.db.models import CompanyName, Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups, position_sync

pytestmark = pytest.mark.db


async def _source(s) -> None:
    if await s.get(Source, "ps") is None:
        s.add(Source(id="ps", platform="telegram", name="ps"))
        await s.flush()


def _vacancy(external_id: str, **metadata) -> Vacancy:
    return Vacancy(source_id="ps", external_id=external_id, title="Dev", source_metadata=metadata)


async def _known(s, name: str) -> bool:
    count = await s.scalar(
        select(func.count()).select_from(CompanyName).where(CompanyName.name == name)
    )
    return bool(count)


async def test_new_vacancy_gets_its_own_position_and_company(session) -> None:
    await _source(session)
    v = _vacancy("1", company="Position Sync Co", seniority="senior")
    position_sync.new_vacancy(session, v)
    await position_sync.apply(session)
    group = await session.get_one(VacancyGroup, v.group_id)
    assert group.canonical_vacancy_id == v.id
    assert group.merged == {"company": "Position Sync Co", "seniority": "senior"}
    assert await _known(session, "Position Sync Co")


async def test_touch_recomputes_the_position(session) -> None:
    await _source(session)
    a, b = _vacancy("a", seniority="senior"), _vacancy("b", seniority="senior")
    for v in (a, b):
        position_sync.new_vacancy(session, v)
    await position_sync.apply(session)
    await groups.link(session, a.id, b.id)
    b.manual_metadata = {"seniority": "middle", "company": "Touched Co"}
    position_sync.touch(session, b)
    await position_sync.apply(session)
    group = await session.get_one(VacancyGroup, a.group_id)
    assert group.merged["company"] == "Touched Co"
    assert await _known(session, "Touched Co")


async def test_without_apply_the_position_is_stale_and_the_guard_fails(db) -> None:
    """The test guard (tests/position_check.py) catches a writer that forgot to touch."""
    async with db.begin() as s:
        await _source(s)
        v = _vacancy("x", seniority="senior")
        position_sync.new_vacancy(s, v)
        await position_sync.apply(s)
        vacancy_id = v.id
    with pytest.raises(AssertionError, match="is stale"):
        async with db.begin() as s:
            v = await s.get_one(Vacancy, vacancy_id)
            v.manual_metadata = {"seniority": "junior"}
