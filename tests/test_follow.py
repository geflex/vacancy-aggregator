"""Data of a vacancy from the platform page (or telegra.ph article) its post links to (spec 005)."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
)
from vacancy_aggregator.connectors.registry import is_redirect, platform_of, vacancy_ref
from vacancy_aggregator.connectors.telegraph import TelegraphConnector, nodes_to_html, parse_page
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.runs import follow
from vacancy_aggregator.runs.follow import FOLLOW_ATTEMPTS, find_target, location
from vacancy_aggregator.runs.pipeline import run_source
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy

HH = "https://hh.ru/vacancy/123"
OUT = "https://api.rvc.global/r/out/448aaace-a470-45d7-a124-2b9cb95b2574"
RVC = "https://app.rvc.global/vacancy/view/torrero-python-614446"
FIXTURE = Path(__file__).parent / "fixtures" / "telegraph" / "getpage.json"
PATH = "AI-Engineer-Python-Developer-10-26"
ARTICLE = f"https://telegra.ph/{PATH}"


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
        edited = await s.get_one(Vacancy, v.id)
        edited.manual_metadata = {"company": "Моя"}
        position_sync.touch(s, edited)
        await position_sync.apply(s)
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


# --- telegra.ph articles (§3.1, B36) ---------------------------------------------------


@pytest.mark.parametrize(
    ("url", "ref"),
    [
        (ARTICLE, (PATH, ARTICLE)),
        (f"https://graph.org/{PATH}/?utm=tg#top", (PATH, ARTICLE)),
        ("http://www.telegra.ph/Senior-Python-Developer-10-23-4",
         ("Senior-Python-Developer-10-23-4", "https://telegra.ph/Senior-Python-Developer-10-23-4")),
        ("https://telegra.ph/", None),
        ("https://telegra.ph/api", None),
        ("https://telegra.ph/file/6a5b15e7.jpg", None),
        (f"https://api.telegra.ph/getPage/{PATH}", None),
        (f"https://nottelegra.ph/{PATH}", None),
    ],
)  # fmt: skip
def test_telegraph_ref(url: str, ref: tuple[str, str] | None) -> None:
    assert vacancy_ref("telegraph", url) == ref


def test_platform_of() -> None:
    assert platform_of(ARTICLE) == "telegraph"  # the badge and «данные с telegra.ph»


def test_find_target_prefers_a_platform_vacancy() -> None:
    both = ["hh", "telegraph"]
    target = find_target(post("", [ARTICLE]), both)
    assert target is not None and (target.key, target.url) == (f"telegraph:{PATH}", ARTICLE)
    # The same article on the other domain is one article.
    assert find_target(post(f"https://graph.org/{PATH}", [ARTICLE]), both) is not None
    assert find_target(post("", [ARTICLE, HH]), both).key == "hh:123"  # type: ignore[union-attr]
    two = post("https://telegra.ph/Other-10-27", [ARTICLE])
    assert find_target(two, both) is None  # two different articles
    # Two different platform vacancies: the post's data, not the article.
    assert find_target(post(f"{HH} https://hh.ru/vacancy/9", [ARTICLE]), both) is None
    assert find_target(post("", [ARTICLE]), ["hh"]) is None  # telegraph not followed


def test_nodes_to_html() -> None:
    nodes = [
        {"tag": "h3", "attrs": {"id": "x"}, "children": ["Задачи <важно>"]},
        {"tag": "p", "children": [{"tag": "a", "attrs": {"href": "/file/a.pdf"}, "children": ["a"]},
                                  {"tag": "br"}, {"tag": "a", "attrs": {"href": "javascript:x"},
                                                  "children": ["b"]}]},
        {"tag": "figure", "children": [{"tag": "img", "attrs": {"src": "/file/1.jpg"}},
                                       {"tag": "figcaption", "children": ["подпись"]}]},
        {"tag": "iframe", "attrs": {"src": "https://youtube.com"}},
    ]  # fmt: skip
    assert nodes_to_html(nodes) == (
        "<h3>Задачи &lt;важно&gt;</h3>"
        '<p><a href="https://telegra.ph/file/a.pdf">a</a><br><a>b</a></p>'
    )


def test_parse_page() -> None:
    data = parse_page(PATH, json.loads(FIXTURE.read_text()))
    assert data is not None
    assert (data.external_id, data.url) == (PATH, ARTICLE)
    assert data.title == "AI Engineer Python Developer"
    assert "<h3" in (data.description_html or "") and "<li>" in (data.description_html or "")
    text = data.description_text or ""
    assert "Компания: DeFacto Group" in text and "FastAPI" in text
    assert "@mariadomanskaya" in text
    assert parse_page(PATH, {"ok": False, "error": "PAGE_NOT_FOUND"}) is None
    with pytest.raises(ConnectorError, match="ACCESS_DENIED"):
        parse_page(PATH, {"ok": False, "error": "ACCESS_DENIED"})


def api(status: int = 200, body: dict | None = None, asked: list[str] | None = None):
    def respond(request: httpx.Request) -> httpx.Response:
        if asked is not None:
            asked.append(str(request.url))
        if body is None:
            return httpx.Response(status, content=FIXTURE.read_bytes())
        return httpx.Response(status, json=body)

    return httpx.MockTransport(respond)


def mirror_api(asked: list[str] | None = None) -> httpx.MockTransport:
    """`api.telegra.ph` is blocked by the provider (a TLS error), `api.graph.org` answers."""
    body = json.loads(FIXTURE.read_text())
    body["result"]["url"] = f"https://graph.org/{PATH}"

    def respond(request: httpx.Request) -> httpx.Response:
        if asked is not None:
            asked.append(str(request.url))
        if request.url.host == "api.telegra.ph":
            raise httpx.ConnectError("certificate verify failed: hostname mismatch")
        return httpx.Response(200, json=body)

    return httpx.MockTransport(respond)


async def test_fetch_one_falls_back_to_the_mirror() -> None:
    asked: list[str] = []
    stored = StoredVacancy(PATH, ARTICLE, "Пост", None)
    data = await TelegraphConnector(mirror_api(asked)).fetch_one(None, stored)  # type: ignore[arg-type]
    assert data is not None and data.title == "AI Engineer Python Developer"
    assert data.url == f"https://graph.org/{PATH}"
    assert asked == [
        f"https://api.telegra.ph/getPage/{PATH}?return_content=true",
        f"https://api.graph.org/getPage/{PATH}?return_content=true",
    ]


async def test_fetch_one(tmp_path) -> None:
    env = EnvSettings(data_dir=tmp_path, save_failures=True)
    ctx = follow.one_vacancy_context(
        SETTINGS.sources[0], SETTINGS, env, DEFAULT_OPTIONS.for_run(env, "tg", 7, "manual")
    )
    asked: list[str] = []
    stored = StoredVacancy(PATH, ARTICLE, "Пост", None)
    data = await TelegraphConnector(api(asked=asked)).fetch_one(ctx, stored)
    assert data is not None and data.title == "AI Engineer Python Developer"
    assert asked == [f"https://api.telegra.ph/getPage/{PATH}?return_content=true"]
    gone = TelegraphConnector(api(body={"ok": False, "error": "PAGE_NOT_FOUND"}))
    assert await gone.fetch_one(ctx, stored) is None
    with pytest.raises(ConnectorError, match=r"api\.graph\.org"):
        # Both hosts answer 5xx: a platform error, not a gone article.
        await TelegraphConnector(api(502, {})).fetch_one(ctx, stored)
    (directory,) = (tmp_path / "failures/tg").iterdir()
    assert json.loads((directory / "meta.json").read_text())["status"] == 502
    assert (directory / "response.txt").is_file()


# --- telegra.ph runs ------------------------------------------------------------------------

TG_SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: tg, platform: telegram, url: "@jobs", follow_links: [hh, telegraph]}
""",
    Path("settings.yaml"),
).settings

ANNOUNCEMENT = "AI Engineer Python Developer | Смотреть вакансию\n\nЗП: от 350 до 500 тыс руб"


async def run_tg(db, tg: FakeTelegram, telegraph: TelegraphConnector, hh: FakeHh | None = None):
    factory = {"telegram": tg, "telegraph": telegraph, "hh": hh or FakeHh()}.__getitem__
    return await run_source("tg", TG_SETTINGS, env=EnvSettings(), sessionmaker=db,
                            connector_factory=factory)  # fmt: skip


@pytest.mark.db
async def test_post_takes_the_article(db) -> None:
    asked: list[str] = []
    tg = FakeTelegram([post(ANNOUNCEMENT, [ARTICLE])])
    result = await run_tg(db, tg, TelegraphConnector(api(asked=asked)))
    assert result.status == "success" and result.created == 1
    v = (await stored(db))["1"]
    assert v.title == "AI Engineer Python Developer"
    assert "Основные задачи" in (v.description_text or "")
    assert "Смотреть вакансию" not in (v.description_text or "")  # only the article (§4)
    assert v.url == "https://t.me/jobs/1" and v.followed_url == ARTICLE
    assert v.raw["post"]["description_text"] == ANNOUNCEMENT
    meta = v.source_metadata
    assert meta["tg.channel"] == "jobs" and meta["company"] == "DeFacto Group"  # not the post's
    assert meta.get("salary_from") == 350000  # extracted from the article's text
    assert "@mariadomanskaya" in meta.get("contacts", [])

    await run_tg(db, tg, TelegraphConnector(api(asked=asked)))  # not loaded again
    assert len(asked) == 1


@pytest.mark.db
async def test_post_takes_the_article_from_the_mirror(db) -> None:
    tg = FakeTelegram([post(ANNOUNCEMENT, [ARTICLE])])
    result = await run_tg(db, tg, TelegraphConnector(mirror_api()))
    assert result.status == "success" and result.created == 1
    v = (await stored(db))["1"]
    assert "Основные задачи" in (v.description_text or "")
    assert v.followed_url == f"https://graph.org/{PATH}"  # the domain that served it


@pytest.mark.db
async def test_platform_vacancy_wins_and_failures_are_retried(db) -> None:
    hh = FakeHh()
    asked: list[str] = []
    await run_tg(
        db, FakeTelegram([post("python", [ARTICLE, HH])]), TelegraphConnector(api(asked=asked)), hh
    )
    assert (await stored(db))["1"].followed_url == HH and hh.asked == [HH] and asked == []

    tg = FakeTelegram([post("python", [ARTICLE], "2")])
    result = await run_tg(db, tg, TelegraphConnector(api(502, {})))
    assert result.status == "partial" and "telegra.ph" in (result.error or "")
    v = (await stored(db))["2"]
    assert v.title == "Пост" and v.followed_url is None and v.raw["follow"]["attempts"] == 1

    tg.items = []  # retried from the stored post
    assert (await run_tg(db, tg, TelegraphConnector(api()))).status == "success"
    assert (await stored(db))["2"].followed_url == ARTICLE
