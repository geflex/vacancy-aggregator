"""Data of a vacancy from the platform page its post links to (spec 005)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
)
from vacancy_aggregator.connectors.registry import is_redirect, vacancy_ref
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.runs import follow
from vacancy_aggregator.runs.follow import FOLLOW_ATTEMPTS, find_target, location
from vacancy_aggregator.runs.pipeline import run_source
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy

HH = "https://hh.ru/vacancy/123"
OUT = "https://api.rvc.global/r/out/448aaace-a470-45d7-a124-2b9cb95b2574"
RVC = "https://app.rvc.global/vacancy/view/torrero-python-614446"


@pytest.mark.parametrize(
    ("platform", "url", "ref"),
    [
        ("hh", "https://spb.hh.ru/vacancy/123?from=tg", ("123", HH)),
        ("hh", "https://hh.ru/search/vacancy?text=python", None),
        ("hh", "https://nothh.ru/vacancy/123", None),
        ("talanto", "https://talanto.work/jobs/5bff3ea0-21f5-4dac-b273-c6df63165b17",
         ("5bff3ea0-21f5-4dac-b273-c6df63165b17",
          "https://talanto.work/jobs/5bff3ea0-21f5-4dac-b273-c6df63165b17")),
        ("hirify", "https://www.hirify.me/jobs/1332443-fullstack-ai?utm=1",
         ("1332443", "https://hirify.me/jobs/1332443-fullstack-ai")),
        ("hirify", "https://hirify.me/companies/acme", None),
        ("rvc", "https://app.rvc.global/vacancy/view/novakid-python-600229",
         ("600229", "https://app.rvc.global/vacancy/view/novakid-python-600229")),
        ("rvc", "https://app.rvc.global/jobs?job=novakid-python-600229",
         ("600229", "https://app.rvc.global/vacancy/view/novakid-python-600229")),
        ("rvc", "https://api.rvc.global/r/out/0d373aff-c9be-44d8-8362-9f9ad3018b48", None),
        ("habr", "https://career.habr.com/vacancies/1000169604?utm_source=tg",
         ("1000169604", "https://career.habr.com/vacancies/1000169604")),
        ("geekjob", "https://geekjob.ru/vacancy/6ae4becc6c112782e605c522",
         ("6ae4becc6c112782e605c522", "https://geekjob.ru/vacancy/6ae4becc6c112782e605c522")),
        ("getmatch", "https://getmatch.ru/vacancies/34287-senior-net-c?s=offers",
         ("34287", "https://getmatch.ru/vacancies/34287")),
    ],
)  # fmt: skip
def test_vacancy_ref(platform: str, url: str, ref: tuple[str, str] | None) -> None:
    assert vacancy_ref(platform, url) == ref


def post(text: str = "", links: list[str] | None = None, external_id: str = "1"):
    return NormalizedVacancy(
        external_id=external_id,
        title="Пост",
        url=f"https://t.me/jobs/{external_id}",
        description_text=text,
        published_at=datetime.now(UTC) - timedelta(hours=1),
        metadata={"tg.channel": "jobs", "tg.links": links or [], "company": "Из поста"},
    )


def test_find_target() -> None:
    target = find_target(post(f"Подробнее: {HH}."), ["hh"])
    assert target is not None and (target.key, target.url) == ("hh:123", HH)
    # The same vacancy twice (a button and the text, another domain) is one link.
    assert find_target(post(HH, ["https://spb.hh.ru/vacancy/123"]), ["hh"]) is not None
    assert find_target(post(f"{HH} https://hh.ru/vacancy/456"), ["hh"]) is None  # several
    assert find_target(post(HH), ["rvc"]) is None  # not a followed platform
    two = post("https://hirify.me/jobs/1-a", [HH])
    assert find_target(two, ["hh", "hirify"]) is None
    assert find_target(two, ["hirify"]).key == "hirify:1"  # type: ignore[union-attr]


def test_is_redirect() -> None:
    assert is_redirect(OUT)
    assert not is_redirect(RVC)
    assert not is_redirect("https://api.rvc.global/v1/jobs")
    assert not is_redirect("https://lnkd.in/abc")  # not a platform's


def test_find_target_through_a_redirect() -> None:
    target = find_target(post("", [OUT]), ["rvc"], {OUT: f"{RVC}?utm_source=telegram"})
    assert target is not None and (target.key, target.url) == ("rvc:614446", RVC)
    assert target.redirects == {OUT: f"{RVC}?utm_source=telegram"}
    assert find_target(post("", [OUT]), ["rvc"], {OUT: "https://torrero.com/jobs"}) is None
    assert find_target(post("", [OUT]), ["rvc"], {OUT: None}) is None


async def test_location() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/r/out/"):
            return httpx.Response(302, headers={"location": f"{RVC}?utm_source=telegram"})
        if request.url.path == "/relative":
            return httpx.Response(301, headers={"location": "/vacancy/view/a-1"})
        return httpx.Response(200)

    transport = httpx.MockTransport(respond)
    assert await location(OUT, transport) == f"{RVC}?utm_source=telegram"
    relative = await location("https://app.rvc.global/relative", transport)
    assert relative == "https://app.rvc.global/vacancy/view/a-1"
    assert await location("https://api.rvc.global/r/other", transport) is None


# --- runs -------------------------------------------------------------------------------------

SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: tg, platform: telegram, url: "@jobs", follow_links: [hh]}
""",
    Path("settings.yaml"),
).settings


class FakeTelegram(Connector):
    platform = "telegram"

    def __init__(self, items: list[NormalizedVacancy]) -> None:
        self.items = items

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        for i in self.items:
            yield i

    async def fetch_one(self, ctx, vacancy):
        return next(i for i in self.items if i.external_id == vacancy.external_id)


class FakeHh(Connector):
    platform = "hh"

    def __init__(self, fail: str | None = None, gone: bool = False) -> None:
        self.fail, self.gone, self.asked = fail, gone, []

    async def fetch(self, ctx):  # pragma: no cover - not used
        yield

    async def fetch_one(self, ctx, vacancy):
        assert ctx.source.platform == "hh"  # the platform's browser profile and pace
        self.asked.append(vacancy.url)
        if self.fail:
            raise ConnectorError(self.fail)
        if self.gone:
            return None
        return NormalizedVacancy(
            external_id="hh-own",
            title="Python разработчик",
            description_text="Описание с hh",
            published_at=datetime(2026, 1, 1, tzinfo=UTC),
            metadata={"company": "Acme", "salary_from": 3000},
        )


async def run(db, tg: FakeTelegram, hh: FakeHh):
    factory = {"telegram": tg, "hh": hh}.__getitem__
    return await run_source("tg", SETTINGS, env=EnvSettings(), sessionmaker=db,
                            connector_factory=factory)  # fmt: skip


async def stored(db) -> dict[str, Vacancy]:
    async with db() as s:
        return {v.external_id: v for v in await s.scalars(select(Vacancy))}


@pytest.mark.db
async def test_post_takes_the_platform_data(db) -> None:
    tg, hh = FakeTelegram([post(f"Вакансия: {HH}")]), FakeHh()
    result = await run(db, tg, hh)
    assert result.status == "success" and result.created == 1
    v = (await stored(db))["1"]
    assert (v.title, v.description_text) == ("Python разработчик", "Описание с hh")
    assert v.source_metadata["company"] == "Acme"  # not the post's
    assert v.source_metadata["tg.channel"] == "jobs"
    assert v.url == "https://t.me/jobs/1" and v.followed_url == HH
    assert v.published_at != datetime(2026, 1, 1, tzinfo=UTC)  # the post's date
    assert v.raw["post"]["description_text"] == f"Вакансия: {HH}"

    async with db.begin() as s:  # manual edits survive, the page is not opened again
        (await s.get_one(Vacancy, v.id)).manual_metadata = {"company": "Моя"}
    assert (await run(db, tg, hh)).updated == 0
    assert hh.asked == [HH]
    v = (await stored(db))["1"]
    assert v.manual_metadata == {"company": "Моя"} and v.title == "Python разработчик"

    tg.items = [post("Ссылку убрали, python")]  # an edited post: its own data again
    await run(db, tg, hh)
    v = (await stored(db))["1"]
    assert v.title == "Пост" and v.followed_url is None


@pytest.mark.db
async def test_keywords_in_the_post_or_the_platform(db) -> None:
    # "python" is only on hh for the first, only in the post for the second.
    items = [post(HH, external_id="1"), post(f"python {HH}", external_id="2")]
    result = await run(db, FakeTelegram(items), FakeHh())
    assert result.created == 2
    no_link = await run(db, FakeTelegram([post("без ссылки", external_id="3")]), FakeHh())
    assert no_link.created == 0  # the keyword filter still holds


@pytest.mark.db
async def test_failed_link_is_retried_on_later_runs(db) -> None:
    tg, hh = FakeTelegram([post(f"python {HH}")]), FakeHh(fail="hh показала капчу")
    result = await run(db, tg, hh)
    assert result.status == "partial" and "капчу" in (result.error or "")
    v = (await stored(db))["1"]
    assert v.title == "Пост" and v.followed_url is None  # the post's data is kept
    assert v.raw["follow"]["attempts"] == 1

    tg.items = []  # the post is not read again: retried from the stored post
    hh.fail = None
    result = await run(db, tg, hh)
    assert result.status == "success" and result.updated == 1
    assert (await stored(db))["1"].followed_url == HH

    gone = FakeTelegram([post(f"python {HH}", external_id="2")])
    result = await run(db, gone, FakeHh(gone=True))
    assert result.status == "partial"
    assert (await stored(db))["2"].raw["follow"]["attempts"] == FOLLOW_ATTEMPTS  # no retries


@pytest.mark.db
async def test_refresh_opens_the_platform_page_again(db) -> None:
    tg, hh = FakeTelegram([post(f"python {HH}")]), FakeHh()
    await run(db, tg, hh)
    async with db.begin() as s:
        vacancy = (await stored(db))["1"]
        run_id = (await enqueue_refresh(s, await s.get_one(Vacancy, vacancy.id), SETTINGS)).id
    factory = {"telegram": tg, "hh": hh}.__getitem__
    status = await refresh_vacancy(run_id, SETTINGS, EnvSettings(), db, connector_factory=factory)
    assert status == "success" and hh.asked == [HH, HH]
    async with db() as s:
        assert (await s.get_one(Run, run_id)).fetched == 1


@pytest.mark.db
async def test_redirect_links_are_expanded_once(db, monkeypatch) -> None:
    leads = {OUT: f"{HH}?from=rvc", f"{OUT}-2": "https://acme.com/jobs/1"}
    asked: list[str] = []

    async def fake_location(url: str) -> str | None:
        asked.append(url)
        return leads[url]

    monkeypatch.setattr(follow, "location", fake_location)
    tg, hh = FakeTelegram([post("python", [OUT]), post("python", [f"{OUT}-2"], "2")]), FakeHh()
    assert (await run(db, tg, hh)).status == "success"
    vacancies = await stored(db)
    assert vacancies["1"].followed_url == HH and vacancies["1"].title == "Python разработчик"
    assert vacancies["1"].raw["follow"]["redirects"] == {OUT: f"{HH}?from=rvc"}
    assert vacancies["2"].followed_url is None and vacancies["2"].title == "Пост"
    assert vacancies["2"].raw["follow"]["redirects"] == {f"{OUT}-2": "https://acme.com/jobs/1"}

    await run(db, tg, hh)  # the posts read again: neither the links nor the page are asked again
    assert sorted(asked) == [OUT, f"{OUT}-2"] and hh.asked == [HH]
    assert (await stored(db))["1"].followed_url == HH


@pytest.mark.db
async def test_failed_redirect_is_expanded_on_the_next_read(db, monkeypatch) -> None:
    async def down(url: str) -> str | None:
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(follow, "location", down)
    tg, hh = FakeTelegram([post("python", [OUT])]), FakeHh()
    result = await run(db, tg, hh)
    assert result.status == "partial" and "раскрыть" in (result.error or "")
    assert (await stored(db))["1"].title == "Пост"

    async def up(url: str) -> str | None:
        return HH

    monkeypatch.setattr(follow, "location", up)
    assert (await run(db, tg, hh)).status == "success"
    assert (await stored(db))["1"].followed_url == HH
