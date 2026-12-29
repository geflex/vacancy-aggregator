"""Spec 036: rechecking by saved filter sets, the common interval and the archive threshold.

The old edit window is gone: known cards are never reopened by the search. Vacancies selected by
saved feed sets are opened by their own links after the run, at most once per interval; an explicit
archive closes at once, an uncertain miss only after the source's threshold.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors import hh
from vacancy_aggregator.connectors.base import Connector, NormalizedVacancy, RunContext, Visit
from vacancy_aggregator.connectors.browser import BlockedError
from vacancy_aggregator.connectors.web_inputs import web_inputs
from vacancy_aggregator.db.models import Exclusion, Vacancy, VacancyRevision
from vacancy_aggregator.domain import recheck, revisions, saved_filters
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db

VID = "138858145"
PAGE = (Path(__file__).parent / "fixtures" / "hh" / f"vacancy-{VID}.html").read_text()
CARD = hh.Card(VID, "Senior Python Backend-разработчик")
NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


def page(*, salary: str = "400") -> str:
    return PAGE.replace("400&nbsp;000", f"{salary}&nbsp;000")


def item(html: str, external_id: str = VID) -> NormalizedVacancy:
    card = hh.Card(external_id, CARD.title)
    result = hh.from_inputs(web_inputs("hh", external_id, html, card, NOW))
    assert result is not None
    return result


def settings(sets: list[int] | None = None, *, misses: int = 3, extra: str = "") -> object:
    return parse_config(
        "keywords: [python]\n"
        f"collection: {{recheck_sets: {sets or []}, archive_misses: {misses}}}\n"
        f"sources: [{{id: hh, platform: hh, schedule: 2h{extra}}}]",
        Path("s.yaml"),
    ).settings


class Platform(Connector):
    """Its search finds nothing; a vacancy opened by its link is `page` (None — not confirmed)."""

    platform = "hh"

    def __init__(self, page: NormalizedVacancy | None, error: Exception | None = None) -> None:
        self.page = page
        self.error = error
        self.opened: list[str] = []

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        return
        yield  # pragma: no cover

    async def fetch_one(self, ctx: RunContext, vacancy) -> NormalizedVacancy | None:
        self.opened.append(vacancy.external_id)
        if self.error is not None:
            raise self.error
        return self.page


class Search(Connector):
    """A search with one card: a new one is opened, a known one is always skipped."""

    platform = "hh"

    def __init__(self, salary: str = "400") -> None:
        self.salary = salary
        self.visits: list[Visit] = []
        self.opened = 0

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        card = hh.Card(VID, CARD.title)
        visit = await ctx.visit(VID, card.title, None)
        self.visits.append(visit)
        if visit is Visit.NEW:
            self.opened += 1
            result = item(page(salary=self.salary))
            result.published_at = datetime.now(UTC) - timedelta(hours=5)
            yield result

    async def fetch_one(self, ctx: RunContext, vacancy) -> NormalizedVacancy | None:
        return item(page(salary=self.salary))


async def collect(db, *, external_id: str = VID, salary: str = "400") -> int:
    from test_revisions_db import store

    result = item(page(salary=salary), external_id)
    result.published_at = datetime.now(UTC) - timedelta(hours=5)
    return await store(db, result)


async def saved_set(db, query: str = "salary_min=300000") -> int:
    async with db.begin() as s:
        return (await saved_filters.create(s, f"set-{query}", query)).id


async def run(db, connector: Connector, config) -> object:
    result = await run_source(
        "hh", config, env=EnvSettings(), sessionmaker=db, connector_factory=lambda _: connector
    )
    assert result.status in ("success", "partial")
    return result


async def unchecked_long_ago(db) -> None:
    async with db.begin() as s:
        await s.execute(update(Vacancy).values(checked_at=datetime.now(UTC) - timedelta(days=2)))


async def revisions_of(db, vacancy_id: int) -> list[VacancyRevision]:
    async with db() as s:
        return list(reversed(await revisions.list_revisions(s, vacancy_id)))


async def test_known_cards_are_never_reopened_by_the_search(db) -> None:
    await run(db, Search(), settings())
    again = Search(salary="450")
    await run(db, again, settings())
    assert again.visits == [Visit.KNOWN] and again.opened == 0
    # The salary on the platform is not picked up without a recheck (no edit window any more).
    async with db() as s:
        vacancy = await s.scalar(select(Vacancy).where(Vacancy.source_id == "hh"))
        assert vacancy is not None and vacancy.source_metadata["salary_from"] == 400000


async def test_a_set_rechecks_a_due_vacancy_and_archives_after_misses(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = await collect(db)
    set_id = await saved_set(db)
    config = settings([set_id], misses=2)

    # Just collected: not due yet.
    fresh = Platform(item(page(salary="450")))
    await run(db, fresh, config)
    assert fresh.opened == []

    await unchecked_long_ago(db)
    checked = Platform(item(page(salary="450")))
    await run(db, checked, config)
    assert checked.opened == [VID]
    (edit,) = await revisions_of(db, vacancy_id)
    assert edit.kind == "collect" and edit.changes["meta.salary_from"]["new"] == 450000

    await unchecked_long_ago(db)
    await run(db, Platform(None), config)  # first miss: still open
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert not vacancy.is_archived and vacancy.misses == 1

    await unchecked_long_ago(db)
    await run(db, Platform(None), config)  # second miss: archived
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert vacancy.is_archived and vacancy.misses == 0
    *_, closed = await revisions_of(db, vacancy_id)
    assert closed.kind == "closed" and not closed.edited


async def test_only_selected_sets_and_not_archived_vacancies_are_rechecked(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    await collect(db)
    other = await collect(db, external_id="138858146", salary="100")
    set_id = await saved_set(db, "salary_min=300000")
    async with db.begin() as s:
        vacancy = await s.get_one(Vacancy, other)
        vacancy.is_archived = True
    await unchecked_long_ago(db)
    connector = Platform(item(page()))
    await run(db, connector, settings([set_id]))
    assert connector.opened == [VID]  # the cheap one is outside the set, the archived one skipped

    # An empty selection rechecks nothing by sets (hidden vacancies are the business of 029).
    await unchecked_long_ago(db)
    none = Platform(item(page()))
    await run(db, none, settings([]))
    assert none.opened == []


async def test_a_platform_error_is_not_a_miss_and_never_archives(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = await collect(db)
    set_id = await saved_set(db)
    config = settings([set_id], misses=1)  # one miss would be enough to archive
    await unchecked_long_ago(db)
    result = await run(db, Platform(None, BlockedError("hh: сайт показывает капчу")), config)
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        assert not vacancy.is_archived and vacancy.misses == 0
    assert "перепроверка" in (result.error or "")


async def test_source_threshold_overrides_the_common_one(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = await collect(db)
    set_id = await saved_set(db)
    config = settings([set_id], misses=3, extra=", archive_misses: 1")
    await unchecked_long_ago(db)
    await run(db, Platform(None), config)
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).is_archived


async def test_limit_takes_the_longest_unchecked_first(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    first = await collect(db, external_id="138858145")
    second = await collect(db, external_id="138858146")
    third = await collect(db, external_id="138858147")
    set_id = await saved_set(db)
    now = datetime.now(UTC)
    async with db.begin() as s:
        await s.execute(
            update(Vacancy).where(Vacancy.id == first).values(checked_at=now - timedelta(days=4))
        )
        await s.execute(
            update(Vacancy).where(Vacancy.id == second).values(checked_at=now - timedelta(days=3))
        )
        await s.execute(
            update(Vacancy).where(Vacancy.id == third).values(checked_at=now - timedelta(days=2))
        )
    config = parse_config(
        "keywords: [python]\n"
        f"collection: {{recheck_sets: [{set_id}], archive_misses: 3}}\n"
        "sources: [{id: hh, platform: hh, schedule: 2h, max_items_per_run: 2}]",
        Path("s.yaml"),
    ).settings
    connector = Platform(item(page()))
    await run(db, connector, config)
    assert connector.opened == ["138858145", "138858146"]


def test_collection_defaults_and_old_keys_are_ignored() -> None:
    loaded = parse_config(
        "keywords: [python]\n"
        "sources: [{id: hh, platform: hh, edit_window: 3d, recheck_interval: 1d}]",
        Path("s.yaml"),
    )
    assert loaded.settings.collection.scheduled is True
    assert loaded.settings.collection.recheck_interval == "1d"
    assert loaded.settings.collection.archive_misses == 3
    assert any("edit_window" in w for w in loaded.warnings)
    assert any("recheck_interval" in w for w in loaded.warnings)


def test_a_saved_query_is_parsed_as_feed_filters() -> None:
    query = recheck.parse_saved_query("q=python&skills=a&skills=b&sort=match&limit=30")
    assert query is not None
    assert (query.q, query.skills) == ("python", ["a", "b"])
    assert recheck.parse_saved_query("salary_min=oops") is None


async def _no_sleep(_: float) -> None:
    return None


async def test_partial_has_priority_over_sets_and_uses_one_slot(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    await collect(db, external_id="138858145")
    partial = await collect(db, external_id="138858146")
    excluded = await collect(db, external_id="138858147")
    await collect(db, external_id="138858148")
    set_id = await saved_set(db)
    await unchecked_long_ago(db)
    async with db.begin() as session:
        await session.execute(
            update(Vacancy)
            .where(Vacancy.id.in_([partial, excluded]))
            .values(partially_fetched=True)
        )
        session.add(Exclusion(source_id="hh", external_id="138858147", title="excluded"))

    connector = Platform(None)
    await run(db, connector, settings([set_id], extra=", max_items_per_run: 3"))
    assert connector.opened == ["138858146", "138858145", "138858148"]


async def test_recheck_skips_handwritten_vacancy_in_connector_feed(db) -> None:
    vacancy_id = await collect(db)
    async with db.begin() as session:
        vacancy = await session.get_one(Vacancy, vacancy_id)
        vacancy.creation_method = "manual"
    await unchecked_long_ago(db)
    connector = Platform(None)
    await run(db, connector, settings([await saved_set(db)], misses=1))
    assert connector.opened == []
    async with db() as session:
        assert not (await session.get_one(Vacancy, vacancy_id)).is_archived
