"""Positions' publication dates (spec 048 §3.3) and the range kept by the collection."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import position_sync, publications
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.vacancy import NormalizedVacancy

pytestmark = pytest.mark.db


def at(day: int, hour: int = 10) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


async def _source(session, source_id: str) -> None:
    if await session.get(Source, source_id) is None:
        session.add(Source(id=source_id, platform=source_id, name=source_id.upper()))
        await session.flush()


def _vacancy(
    external_id: str,
    *,
    source: str = "hh",
    first: datetime | None = None,
    last: datetime | None = None,
    seen: datetime | None = None,
) -> Vacancy:
    return Vacancy(
        source_id=source,
        external_id=external_id,
        title=external_id,
        published_at=last,
        first_published_at=first,
        last_published_at=last,
        first_seen_at=seen or at(1),
    )


async def _position(session, *members: Vacancy) -> int:
    """Put these vacancies into one position and return its id."""
    for source in {m.source_id for m in members}:
        await _source(session, source)
    group = VacancyGroup()
    session.add(group)
    await session.flush()
    for member in members:
        member.group_id = group.id
        session.add(member)
    await session.flush()
    position_sync.touch(session, *members)
    await position_sync.apply(session)
    return group.id


async def test_extremes_and_their_sources(session) -> None:
    members = (
        _vacancy("hh-1", first=at(3), last=at(5)),
        _vacancy("rvc-1", source="rvc", first=at(24), last=at(24)),
    )
    group_id = await _position(session, *members)
    found = await publications.group_publications(session, {group_id})
    assert found[group_id] == publications.GroupPublication(
        first_at=at(3), first_source_id="hh", last_at=at(24), last_source_id="rvc"
    )


async def test_equal_dates_take_the_smaller_vacancy(session) -> None:
    members = (
        _vacancy("hh-1", first=at(3), last=at(24)),
        _vacancy("rvc-1", source="rvc", first=at(3), last=at(24)),
    )
    group_id = await _position(session, *members)
    found = await publications.group_publications(session, {group_id})
    # Both members give both dates: the smaller id is the first one added.
    assert found[group_id].first_source_id == "hh"
    assert found[group_id].last_source_id == "hh"


async def test_single_vacancy(session) -> None:
    member = _vacancy("hh-1", first=at(3), last=at(3))
    group_id = await _position(session, member)
    assert (await publications.group_publications(session, {group_id}))[group_id] == (
        publications.GroupPublication(
            first_at=at(3), first_source_id="hh", last_at=at(3), last_source_id="hh"
        )
    )


async def test_undated_duplicate_does_not_win(session) -> None:
    """A duplicate found later without a platform date must not replace a real date."""
    members = (
        _vacancy("hh-1", first=at(3), last=at(5)),
        _vacancy("rvc-1", source="rvc", seen=at(20)),
    )
    group_id = await _position(session, *members)
    dates = (await publications.group_publications(session, {group_id}))[group_id]
    assert (dates.first_at, dates.first_source_id) == (at(3), "hh")
    assert (dates.last_at, dates.last_source_id) == (at(5), "hh")


async def test_no_platform_dates_fall_back_to_discovery(session) -> None:
    members = (
        _vacancy("hh-1", seen=at(4)),
        _vacancy("rvc-1", source="rvc", seen=at(2)),
    )
    group_id = await _position(session, *members)
    dates = (await publications.group_publications(session, {group_id}))[group_id]
    assert (dates.first_at, dates.first_source_id) == (at(2), "rvc")
    assert (dates.last_at, dates.last_source_id) == (at(4), "hh")


async def test_collection_widens_the_range(session) -> None:
    await _source(session, "hh")

    def item(published: datetime | None) -> NormalizedVacancy:
        return NormalizedVacancy(external_id="1", title="Python", published_at=published)

    await upsert_vacancy(session, "hh", item(at(10)))
    stored = await session.scalar(select(Vacancy).where(Vacancy.external_id == "1"))
    assert stored is not None
    assert (stored.first_published_at, stored.last_published_at) == (at(10), at(10))

    await upsert_vacancy(session, "hh", item(at(3)))  # republished earlier
    await session.refresh(stored)
    assert (stored.first_published_at, stored.last_published_at) == (at(3), at(10))

    await upsert_vacancy(session, "hh", item(at(20)))  # republished later
    await session.refresh(stored)
    assert (stored.first_published_at, stored.last_published_at) == (at(3), at(20))

    await upsert_vacancy(session, "hh", item(None))  # the platform dropped the date
    await session.refresh(stored)
    assert (stored.first_published_at, stored.last_published_at) == (at(3), at(20))
