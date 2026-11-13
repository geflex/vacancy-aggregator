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
    external_id: str, title: str, text: str = "", age_days: float = 1, **metadata
) -> NormalizedVacancy:
    return NormalizedVacancy(
        external_id=external_id,
        title=title,
        description_text=text,
        published_at=NOW - timedelta(days=age_days),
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


async def test_unexpected_connector_exception_is_a_failed_run(db) -> None:
    def factory(_: str) -> Connector:
        raise RuntimeError("boom")

    result = await run_source("fake", SETTINGS, env=EnvSettings(), sessionmaker=db,
                              connector_factory=factory)  # fmt: skip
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
    from vacancy_aggregator.domain.vacancies import is_known

    await run(db, FakeConnector([item("1", "Python dev", "text"), item("2", "Python lead")]))
    async with db() as s:
        await s.execute(
            update(Vacancy).where(Vacancy.external_id == "2").values(description_text=None)
        )
        await s.commit()
        assert await is_known(s, "fake", "1")
        assert not await is_known(s, "fake", "2")  # reopened next run to get the description
