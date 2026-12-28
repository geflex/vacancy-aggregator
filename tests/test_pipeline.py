"""Run pipeline against Postgres with a fake connector (plan §4.2, spec §4, §5.3, §5.4)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
)
from vacancy_aggregator.db.models import Exclusion, Run, Source, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.vacancies import is_known
from vacancy_aggregator.runs.pipeline import RunInProgress, run_source

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    """
keywords: [python, "data engineer"]
exclude_keywords: [стажёр]
sources:
  - {id: fake, platform: talanto}
  - {id: other, platform: talanto}
""",
    Path("settings.yaml"),
).settings

NOW = datetime.now(UTC)  # fixed per test session: repeated runs see identical items


def item(
    external_id: str,
    title: str,
    text: str = "",
    *,
    partial: bool = False,
    age_days: float = 1,
    **metadata,
) -> NormalizedVacancy:
    return NormalizedVacancy(
        external_id=external_id,
        title=title,
        description_text=text,
        published_at=NOW - timedelta(days=age_days),
        partially_fetched=partial,
        metadata=metadata,
    )


class FakeConnector(Connector):
    platform = "talanto"

    def __init__(self, items: list[NormalizedVacancy], fail: str | None = None) -> None:
        self.items, self.fail, self.closed = items, fail, False
        self.seen_cursor: object = "unset"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        self.seen_cursor = ctx.cursor
        for i in self.items:
            yield i
        if self.fail:
            raise ConnectorError(self.fail)
        ctx.set_cursor({"last": self.items[0].external_id if self.items else None})

    async def close(self) -> None:
        self.closed = True


async def run(db: async_sessionmaker[AsyncSession], connector: FakeConnector, source: str = "fake"):
    return await run_source(
        source, SETTINGS, env=EnvSettings(), sessionmaker=db, connector_factory=lambda _: connector
    )


async def vacancies(db: async_sessionmaker[AsyncSession]) -> dict[str, Vacancy]:
    async with db() as s:
        return {v.external_id: v for v in await s.scalars(select(Vacancy))}


async def test_keyword_filter_and_counters(db) -> None:
    connector = FakeConnector(
        [
            item("1", "Python-разработчик", "Ищем в команду"),
            item("2", "Java developer"),
            item("3", "Senior Data Engineer"),  # phrase keyword
            item("4", "Python стажёр"),  # excluded keyword
            item("5", "Engineer", "data pipelines"),  # words of the phrase, not the phrase
        ]
    )
    result = await run(db, connector)
    assert (result.status, result.fetched, result.matched, result.created) == ("success", 5, 2, 2)
    assert set(await vacancies(db)) == {"1", "3"}
    assert connector.closed
    assert [n.title for n in result.new] == ["Python-разработчик", "Senior Data Engineer"]


async def test_partially_fetched(db) -> None:
    connector = FakeConnector(
        [
            item("1", "Partial matched", "python", partial=True),
            item("2", "Partial unmatched", "text", partial=True),
        ]
    )
    result = await run(db, connector)
    assert (result.status, result.fetched, result.matched, result.created) == ("partial", 2, 2, 2)
    assert result.partially_fetched == 2
    items = await vacancies(db)
    assert set(items) == {"1", "2"}
    assert all(v.partially_fetched and v.misses for v in items.values())
    assert connector.closed
    assert [n.title for n in result.new] == ["Partial matched", "Partial unmatched"]


async def test_rerun_upserts_and_keeps_manual_overrides(db) -> None:
    await run(db, FakeConnector([item("1", "Python dev", "", company="Acme", salary_from=100)]))
    async with db.begin() as s:
        v = await s.scalar(select(Vacancy))
        v.manual_metadata = {"company": "Acme Corp", "note": "звонили"}
        position_sync.touch(s, v)
        await position_sync.apply(s)

    connector = FakeConnector([item("1", "Python dev v2", "", company="Acme Ltd", salary_from=200)])
    result = await run(db, connector)
    assert (result.created, result.updated) == (0, 1)
    assert connector.seen_cursor == {"last": "1"}

    v = (await vacancies(db))["1"]
    assert v.title == "Python dev v2"
    assert v.source_metadata["company"] == "Acme Ltd"
    assert v.manual_metadata == {"company": "Acme Corp", "note": "звонили"}
    assert v.effective_metadata["company"] == "Acme Corp"
    assert v.effective_metadata["salary_from"] == 200

    result = await run(
        db, FakeConnector([item("1", "Python dev v2", "", company="Acme Ltd", salary_from=200)])
    )
    assert (result.created, result.updated) == (0, 0)


async def test_partial_rerun_updates_feed_data_and_counts_misses(db) -> None:
    """Never-loaded: rerun with still-partial detail updates feed data, misses grows."""
    await run(db, FakeConnector([item("1", "Python dev", "feed v1", partial=True)]))
    v = (await vacancies(db))["1"]
    assert v.partially_fetched and v.misses == 1

    result = await run(db, FakeConnector([item("1", "Python dev", "feed v2", partial=True)]))
    assert (result.created, result.updated) == (0, 1)  # feed data is all we have — updating is safe
    v = (await vacancies(db))["1"]
    assert v.partially_fetched
    assert v.misses == 2
    assert v.description_text == "feed v2"


async def test_partial_becomes_complete(db) -> None:
    """Detail opens: partially_fetched clears (monotonic), misses resets, full data applied."""
    await run(db, FakeConnector([item("1", "Python dev", "feed", partial=True)]))
    v = (await vacancies(db))["1"]
    assert v.partially_fetched and v.misses == 1

    result = await run(db, FakeConnector([item("1", "Python dev", "full detail", partial=False)]))
    assert (result.created, result.updated) == (0, 1)
    v = (await vacancies(db))["1"]
    assert not v.partially_fetched
    assert v.misses == 0
    assert v.description_text == "full detail"


async def test_complete_then_partial_keeps_detail_data(db) -> None:
    """Detail loaded before, fails now: feed data must NOT overwrite detail data.

    misses grows (counts toward archive threshold), partially_fetched stays false
    (monotonic: false → true never happens), the run reports no content update.
    """
    await run(db, FakeConnector([item("1", "Python dev", "full detail", partial=False)]))
    v = (await vacancies(db))["1"]
    assert not v.partially_fetched and v.misses == 0
    updated_at_before = v.updated_at

    result = await run(db, FakeConnector([item("1", "Python dev", "feed snippet", partial=True)]))
    assert (result.created, result.updated) == (0, 0)  # skip_content → not "updated"
    assert result.status == "partial"  # connector yielded a partial item

    v = (await vacancies(db))["1"]
    assert not v.partially_fetched  # monotonic
    assert v.misses == 1  # counts toward archive threshold
    assert v.description_text == "full detail"  # feed data did not overwrite detail data
    assert v.updated_at == updated_at_before  # content didn't change → no content-update marker


async def test_complete_partial_complete_cycle(db) -> None:
    """Loaded → failed recheck → loaded again: misses resets, new detail applies."""
    await run(db, FakeConnector([item("1", "Python dev", "full v1", partial=False)]))
    await run(db, FakeConnector([item("1", "Python dev", "feed snippet", partial=True)]))
    v = (await vacancies(db))["1"]
    assert not v.partially_fetched and v.misses == 1

    result = await run(db, FakeConnector([item("1", "Python dev", "full v2", partial=False)]))
    assert (result.created, result.updated) == (0, 1)
    v = (await vacancies(db))["1"]
    assert not v.partially_fetched
    assert v.misses == 0
    assert v.description_text == "full v2"


async def test_extracted_metadata_fills_only_empty_fields(db) -> None:
    text = "Компания: Initech\nЗП: 3000-4000$\nУдалённо"
    await run(db, FakeConnector([item("1", "Python dev", text, company="Platform Co")]))
    v = (await vacancies(db))["1"]
    assert v.source_metadata["company"] == "Platform Co"
    assert v.metadata_origin["company"] == "platform"
    assert v.source_metadata["salary_from"] == 3000
    assert v.metadata_origin["salary_from"] == "extracted"
    assert v.source_metadata["work_format"] == ["remote"]


async def test_excluded_vacancies_are_skipped(db) -> None:
    await run(db, FakeConnector([]))  # creates source rows
    async with db.begin() as s:
        s.add(Exclusion(source_id="fake", external_id="1", title="Python dev"))
    result = await run(db, FakeConnector([item("1", "Python dev"), item("2", "Python lead")]))
    assert (result.skipped, result.created) == (1, 1)
    assert set(await vacancies(db)) == {"2"}


async def test_connector_failure_keeps_items_and_cursor(db) -> None:
    await run(db, FakeConnector([item("1", "Python dev")]))
    result = await run(db, FakeConnector([item("2", "Python lead")], fail="нет доступа к @x"))
    assert result.status == "failed"
    assert result.error == "нет доступа к @x"
    assert set(await vacancies(db)) == {"1", "2"}  # what was fetched before the error is kept
    async with db() as s:
        source = await s.get(Source, "fake")
        assert source.cursor == {"last": "1"}
        assert source.last_run_status == "failed"
        runs = (await s.scalars(select(Run).order_by(Run.id))).all()
    assert [r.status for r in runs] == ["success", "failed"]
    assert runs[1].error == "нет доступа к @x" and runs[1].finished_at is not None


async def test_unexpected_connector_exception_is_a_failed_run(db, tmp_path) -> None:
    def factory(_: str) -> Connector:
        raise RuntimeError("boom")

    env = EnvSettings(data_dir=tmp_path, save_failures=True)
    result = await run_source("fake", SETTINGS, env=env, sessionmaker=db, connector_factory=factory)
    (directory,) = (tmp_path / "failures/fake").iterdir()
    assert directory.name.endswith(f"-{result.run_id}")
    assert [p.name for p in directory.iterdir()] == ["meta.json"]
    assert result.status == "failed" and "boom" in result.error


async def test_concurrent_run_of_same_source_is_rejected(db) -> None:
    import asyncio

    started = asyncio.Event()
    release = asyncio.Event()

    class Slow(FakeConnector):
        async def fetch(self, ctx):
            started.set()
            await release.wait()
            for i in []:
                yield i

    first = asyncio.create_task(run(db, Slow([])))
    await started.wait()
    with pytest.raises(RunInProgress):
        await run(db, FakeConnector([]))
    await run(db, FakeConnector([]), source="other")  # other sources are not blocked
    release.set()
    assert (await first).status == "success"


async def test_vacancies_older_than_max_age_are_never_stored(db) -> None:
    settings = parse_config(
        "keywords: [python]\nmax_age: 7d\nsources: [{id: fake, platform: talanto, max_age: 3d}]",
        Path("settings.yaml"),
    ).settings
    connector = FakeConnector(
        [item("1", "Python dev", age_days=1), item("2", "Python lead", age_days=5)]
    )
    result = await run_source(
        "fake", settings, env=EnvSettings(), sessionmaker=db, connector_factory=lambda _: connector
    )
    assert (result.fetched, result.matched, result.created) == (2, 1, 1)
    assert set(await vacancies(db)) == {"1"}


async def test_empty_source_keywords_turn_the_filter_off(db) -> None:
    settings = parse_config(
        "keywords: [python]\nexclude_keywords: [стажёр]\n"
        "sources: [{id: fake, platform: rvc, keywords: []}]",
        Path("settings.yaml"),
    ).settings
    connector = FakeConnector([item("1", "Go developer"), item("2", "Go стажёр")])
    result = await run_source(
        "fake", settings, env=EnvSettings(), sessionmaker=db, connector_factory=lambda _: connector
    )
    assert (result.fetched, result.matched) == (2, 1)  # exclude keywords still apply
    assert set(await vacancies(db)) == {"1"}


async def test_vacancy_without_description_is_not_known(db) -> None:
    await run(db, FakeConnector([item("1", "Python dev", "text"), item("2", "Python lead")]))
    async with db() as s:
        await s.execute(
            update(Vacancy).where(Vacancy.external_id == "2").values(description_text=None)
        )
        await s.commit()
        assert await is_known(s, "fake", "1")
        assert not await is_known(s, "fake", "2")  # reopened next run to get the description


async def test_vacancy_with_error_is_not_known(db) -> None:
    await run(
        db,
        FakeConnector([item("1", "Python dev", "text"), item("2", "Python lead", partial=True)]),
    )
    async with db() as s:
        await s.execute(
            update(Vacancy).where(Vacancy.external_id == "2").values(partially_fetched=True)
        )
        await s.commit()
        assert await is_known(s, "fake", "1")
        assert not await is_known(s, "fake", "2")  # reopened next run


async def test_partial_recovered_after_it_leaves_search(db) -> None:
    opened = []

    class Search(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            opened.append(vacancy.url)
            return item(vacancy.external_id, "Python dev", "full description")

    partial = item("1", "Developer", partial=True)
    partial.error = "timeout"
    partial.url = "https://talanto.work/jobs/1"
    first = await run(db, Search([item("2", "Python lead"), partial]))
    assert opened == []
    original = (await vacancies(db))["1"]
    assert original.error == "timeout"
    async with db() as session:
        assert (await session.get_one(Run, first.run_id)).partially_fetched == 1

    second = await run(db, Search([item("3", "Python junior")]))
    assert (second.status, second.created, second.updated) == ("success", 1, 1)
    recovered = (await vacancies(db))["1"]
    assert recovered.id == original.id
    assert recovered.description_text == "full description"
    assert not recovered.partially_fetched and recovered.error is None and recovered.misses == 0
    await run(db, Search([]))
    assert opened == [partial.url]


async def test_partial_recheck_stops_after_gone(db) -> None:
    from vacancy_aggregator.connectors.base import GoneError

    opened = []

    class Search(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            opened.append(vacancy.external_id)
            raise GoneError("410")

    await run(db, Search([item("1", "Developer", partial=True)]))
    await run(db, Search([]))
    assert (await vacancies(db))["1"].is_archived
    await run(db, Search([]))
    assert opened == ["1"]


async def test_partial_defers_missing_keyword_but_filters_known_stop_words_and_age(db):
    result = await run(
        db,
        FakeConnector(
            [
                item("1", "Developer", partial=True),
                item("2", "Python стажёр", partial=True),
                item("3", "Developer", partial=True, age_days=9999),
            ]
        ),
    )
    assert (result.fetched, result.partially_fetched, result.created) == (3, 3, 1)
    assert set(await vacancies(db)) == {"1"}


@pytest.mark.parametrize("via_search", [False, True])
@pytest.mark.parametrize("text", ["Java", "Python стажёр"])
async def test_unmatched_detail_discards_only_the_pending_card(db, via_search, text):
    await run(db, FakeConnector([item("1", "Developer", partial=True)]))
    detail = item("1", "Developer", text)

    class Search(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            assert not via_search
            return detail

    result = await run(db, Search([detail] if via_search else []))
    assert (result.status, result.created, result.updated) == ("success", 0, 0)
    assert not await vacancies(db)
    async with db() as session:
        assert await session.scalar(select(Exclusion.id)) is None
    # A later matching publication with the same ID is still eligible.
    assert (await run(db, FakeConnector([item("1", "Developer", "Python")]))).created == 1


@pytest.mark.parametrize("via_search", [False, True])
async def test_unmatched_detail_keeps_manual_edits(db, via_search):
    await run(db, FakeConnector([item("1", "Developer", partial=True)]))
    async with db.begin() as session:
        row = await session.scalar(select(Vacancy))
        row.manual_metadata = {"company": "My company"}
        position_sync.touch(session, row)
        await position_sync.apply(session)

    class Search(FakeConnector):
        async def fetch_one(self, ctx, vacancy):
            return item("1", "Developer", "Java")

    await run(db, Search([item("1", "Developer", "Java")] if via_search else []))
    stored = (await vacancies(db))["1"]
    assert stored.manual_metadata == {"company": "My company"}
    assert not stored.partially_fetched


@pytest.mark.parametrize("threshold", [1, 3])
async def test_feed_miss_closes_immediately_at_source_threshold(db, threshold):
    settings = SETTINGS.model_copy(deep=True)
    settings.source("fake").archive_misses = threshold
    for attempt in range(1, threshold + 1):
        connector = FakeConnector([item("1", "Developer", partial=True)])
        result = await run_source(
            "fake",
            settings,
            env=EnvSettings(),
            sessionmaker=db,
            connector_factory=lambda _, current=connector: current,
        )
        assert result.status == "partial"
        vacancy = (await vacancies(db))["1"]
        assert vacancy.is_archived == (attempt == threshold)
        assert vacancy.misses == (0 if vacancy.is_archived else attempt)
    async with db() as session:
        assert await is_known(session, "fake", "1")


async def test_miss_without_partial_flag_does_not_enter_recovery_queue(db):
    await run(db, FakeConnector([item("1", "Python developer", "full details")]))
    await run(db, FakeConnector([item("1", "Python developer", partial=True)]))
    result = await run(db, FakeConnector([]))
    assert result.status == "success"
    assert (await vacancies(db))["1"].misses == 1
