"""Publication dates of a vacancy (spec 048 §3.1): the range only widens."""

from datetime import UTC, datetime

from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.publications import remember


def at(day: int) -> datetime:
    return datetime(2026, 11, day, 11, 17, tzinfo=UTC)


def vacancy(
    published: datetime | None = None,
    first: datetime | None = None,
    last: datetime | None = None,
) -> Vacancy:
    return Vacancy(
        source_id="hh",
        external_id="1",
        title="Python",
        published_at=published,
        first_published_at=first,
        last_published_at=last,
    )


def test_new_date_starts_the_range() -> None:
    v = vacancy()
    remember(v, at(3))
    assert (v.first_published_at, v.last_published_at) == (at(3), at(3))


def test_empty_date_changes_nothing() -> None:
    v = vacancy(published=at(10), first=at(3), last=at(10))
    remember(v, None)
    assert (v.first_published_at, v.last_published_at) == (at(3), at(10))


def test_inside_the_range_changes_nothing() -> None:
    v = vacancy(published=at(10), first=at(3), last=at(24))
    remember(v, at(10))
    assert (v.first_published_at, v.last_published_at) == (at(3), at(24))


def test_earlier_date_moves_the_start() -> None:
    v = vacancy(published=at(3), first=at(3), last=at(24))
    remember(v, at(1))
    assert (v.first_published_at, v.last_published_at) == (at(1), at(24))


def test_later_date_moves_the_end() -> None:
    v = vacancy(published=at(24), first=at(3), last=at(24))
    remember(v, at(30))
    assert (v.first_published_at, v.last_published_at) == (at(3), at(30))


def test_stored_date_seeds_an_empty_range() -> None:
    """A vacancy stored before the range existed keeps its date as the range's start."""
    v = vacancy(published=at(3))
    remember(v, at(24))
    assert (v.first_published_at, v.last_published_at) == (at(3), at(24))
