"""Spec 029 §4: a hidden position returns when the employer changes a hiding reason.

Items come from a saved hh page and a TG post, as in the spec 028 tests; the employer's edit is
an edited page or post collected again.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update
from test_revisions_db import COLLECT, SETTINGS, item, page, tg_post

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.config.models import HidingSettings
from vacancy_aggregator.connectors.base import Connector, NormalizedVacancy, UnavailableError
from vacancy_aggregator.connectors.browser import BlockedError
from vacancy_aggregator.db.models import Vacancy, VacancyGroup, VacancyInput
from vacancy_aggregator.domain import groups, hide_watch, position_sync
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import UpsertResult, reextract, upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.runs.pipeline import run_source

pytestmark = pytest.mark.db

BETTER = HidingSettings()
ANY = HidingSettings.model_validate({"return": "any"})
TG = "Python developer\nЗарплата: {} 000 руб\nУдалённо"


async def collect(
    db, it: NormalizedVacancy, hiding: HidingSettings = BETTER, source: str = "hh"
) -> UpsertResult:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        text = f"{it.title}\n{it.description_text or ''}"
        return await upsert_vacancy(
            s, source, it, extract_metadata(text), revision=COLLECT, hiding=hiding
        )


async def hide(db, vacancy_id: int, *reasons: str) -> None:
    async with db.begin() as s:
        await groups.share(
            s, await s.get_one(Vacancy, vacancy_id), hidden=True, hide_reasons=list(reasons)
        )


async def position(db, vacancy_id: int) -> VacancyGroup:
    async with db() as s:
        vacancy = await s.get_one(Vacancy, vacancy_id)
        return await s.get_one(VacancyGroup, vacancy.group_id)


async def test_raised_salary_returns_the_position(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    snapshot = (await position(db, vacancy_id)).hide_snapshot
    salary = {"from": 400000, "to": None, "currency": "RUB", "period": "month"}
    assert snapshot == {str(vacancy_id): {"salary": salary}}
    assert (await collect(db, item(page(salary="500")))).returned
    group = await position(db, vacancy_id)
    assert (group.hidden, group.hidden_at, group.hide_snapshot) == (False, None, None)
    assert group.returned_at is not None and group.hide_reasons == ["salary"]
    (change,) = group.returned_changes
    assert change["field"] == "salary" and change["vacancy_id"] == vacancy_id
    assert (change["old"]["from"], change["new"]["from"]) == (400000, 500000)
    assert change["manual"] is None


async def test_lowered_salary_returns_only_in_any(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    assert not (await collect(db, item(page(salary="300")))).returned
    assert (await position(db, vacancy_id)).hidden
    assert (await collect(db, item(page(salary="200")), ANY)).returned


async def test_salary_from_the_post_text(db) -> None:
    vacancy_id = (await collect(db, tg_post(TG.format(200)), source="tg")).vacancy_id
    await hide(db, vacancy_id, "salary")
    async with db.begin() as s:  # a new registry or extractor version: no revision, no return
        await reextract(s, "tg")
    assert (await position(db, vacancy_id)).hidden
    assert (await collect(db, tg_post(TG.format(300)), source="tg")).returned


async def test_an_edit_back_to_the_snapshot_is_no_return(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    assert not (await collect(db, item(page(salary="300")))).returned  # lower: not better
    # Up again to what it was hidden with: better than before, but nothing new.
    assert not (await collect(db, item(page()))).returned
    assert (await position(db, vacancy_id)).hidden


async def test_a_manual_salary_does_not_block(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    async with db.begin() as s:
        v = await s.get_one(Vacancy, vacancy_id)
        v.manual_metadata = {"salary_from": 450000, "salary_currency": "RUB"}
        position_sync.touch(s, v)
        await position_sync.apply(s)
    await hide(db, vacancy_id, "salary")
    assert (await collect(db, item(page(salary="500")))).returned
    (change,) = (await position(db, vacancy_id)).returned_changes
    assert change["manual"]["from"] == 450000


async def test_an_edit_outside_the_reasons_is_no_return(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "experience", "company")
    assert not (await collect(db, item(page(text="Мы переписали описание")), ANY)).returned
    assert (await position(db, vacancy_id)).hidden


async def test_requirements_watch_the_text(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "requirements")
    assert (await collect(db, item(page(text="Мы переписали описание")), ANY)).returned
    (change,) = (await position(db, vacancy_id)).returned_changes
    assert (change["field"], change["old"], change["new"]) == ("description_text", None, None)


async def test_a_switched_off_reason_is_no_return(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    off = HidingSettings.model_validate({"reasons": {"salary": "off"}})
    assert not (await collect(db, item(page(salary="500")), off)).returned


async def test_any_vacancy_of_the_position_returns_it(db) -> None:
    hh_id = (await collect(db, item(page()))).vacancy_id
    tg_id = (await collect(db, tg_post(TG.format(200)), source="tg")).vacancy_id
    async with db.begin() as s:
        await groups.link(s, hh_id, tg_id, manual=True)
    await hide(db, hh_id, "salary")
    assert set((await position(db, hh_id)).hide_snapshot) == {str(hh_id), str(tg_id)}
    assert (await collect(db, tg_post(TG.format(300)), source="tg")).returned
    assert not (await position(db, hh_id)).hidden


async def test_hiding_again_drops_the_mark_and_keeps_the_reasons(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    await collect(db, item(page(salary="500")))
    async with db.begin() as s:
        await groups.keep(s, await s.get_one(Vacancy, vacancy_id))
    assert (await position(db, vacancy_id)).returned_at is None
    await collect(db, item(page(salary="600")))  # visible now: nothing to return
    async with db.begin() as s:
        await groups.share(s, await s.get_one(Vacancy, vacancy_id), hidden=True)
    group = await position(db, vacancy_id)
    assert group.hide_reasons == ["salary"]
    assert group.hide_snapshot[str(vacancy_id)]["salary"]["from"] == 600000


# --- the recheck of hidden vacancies in a run (§4.4) ----------------------------------------

RECHECK = parse_config(
    "keywords: [python]\nmax_age: 3650d\n"
    "sources: [{id: hh, platform: hh, schedule: 2h, edit_window: '0'}]",
    Path("s.yaml"),
).settings


class Platform(Connector):
    """Its search finds nothing; a vacancy opened by its link is `page` (None — gone)."""

    platform = "hh"

    def __init__(self, page: NormalizedVacancy | None, error: Exception | None = None) -> None:
        self.page, self.error, self.opened = page, error, 0

    async def fetch(self, ctx):
        return
        yield  # pragma: no cover

    async def fetch_one(self, ctx, vacancy):
        self.opened += 1
        if self.error is not None:
            raise self.error
        return self.page


async def run(db, connector: Connector):
    return await run_source(
        "hh", RECHECK, sessionmaker=db, env=EnvSettings(), connector_factory=lambda _: connector
    )


async def opened_long_ago(db, vacancy_id: int) -> None:
    async with db.begin() as s:
        await s.execute(
            update(VacancyInput)
            .where(VacancyInput.vacancy_id == vacancy_id)
            .values(fetched_at=datetime.now(UTC) - timedelta(days=2))
        )


async def test_a_run_opens_hidden_vacancies_outside_the_window(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    # Fetched by the real clock: the run compares with it (a fixed date goes stale in a day).
    vacancy_id = (await collect(db, item(page(), datetime.now(UTC)))).vacancy_id
    await hide(db, vacancy_id, "salary")
    platform = Platform(item(page(salary="500")))
    await run(db, platform)
    assert platform.opened == 0  # opened just now: not due yet
    await opened_long_ago(db, vacancy_id)
    result = await run(db, platform)
    assert platform.opened == 1 and result.returned == 1
    assert not (await position(db, vacancy_id)).hidden


async def test_without_watched_reasons_nothing_is_opened(db) -> None:
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "company")
    await opened_long_ago(db, vacancy_id)
    platform = Platform(item(page(salary="500")))
    await run(db, platform)
    assert platform.opened == 0
    async with db() as s:
        due = await hide_watch.due_hidden(
            s, "hh", BETTER, now=datetime.now(UTC), max_age=timedelta(days=3650),
            interval=timedelta(days=1), limit=10,
        )  # fmt: skip
    assert due == []


async def test_archived_hidden_vacancies_are_opened_too(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    await opened_long_ago(db, vacancy_id)
    await run(db, Platform(None))  # gone from the platform
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).is_archived
    assert (await position(db, vacancy_id)).hidden
    await opened_long_ago(db, vacancy_id)
    await run(db, Platform(item(page())))  # back, the same conditions: stays hidden
    assert (await position(db, vacancy_id)).hidden
    await opened_long_ago(db, vacancy_id)
    result = await run(db, Platform(item(page(salary="500"))))  # back with a raise
    assert result.returned == 1


async def test_a_hidden_vacancy_unavailable_on_the_platform_does_not_stop_the_recheck(
    db, monkeypatch
) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    await opened_long_ago(db, vacancy_id)
    # hh answers 403 with an ordinary page for a vacancy hidden from search: gone for us.
    result = await run(db, Platform(None, UnavailableError("hh: HTTP 403 — страница недоступна")))
    assert result.status == "success" and result.error is None
    async with db() as s:
        assert (await s.get_one(Vacancy, vacancy_id)).is_archived
    assert (await position(db, vacancy_id)).hidden


async def test_a_real_block_stops_the_recheck(db, monkeypatch) -> None:
    monkeypatch.setattr("vacancy_aggregator.runs.recheck.asyncio.sleep", _no_sleep)
    vacancy_id = (await collect(db, item(page()))).vacancy_id
    await hide(db, vacancy_id, "salary")
    await opened_long_ago(db, vacancy_id)
    result = await run(db, Platform(None, BlockedError("hh: сайт показывает капчу")))
    assert result.status == "partial"
    assert "перепроверка скрытых прервана" in (result.error or "")
    async with db() as s:  # a block is not a gone vacancy: nothing is archived
        assert not (await s.get_one(Vacancy, vacancy_id)).is_archived


async def _no_sleep(_: float) -> None:
    return None
