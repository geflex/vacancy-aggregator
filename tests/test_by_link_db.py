"""Adding a vacancy by a link (spec 023) against Postgres: the run, duplicates, linking, API."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_resumes, get_session, get_store
from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    UnavailableError,
)
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.domain import groups, position_sync
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.domain.same_page import link_same_page
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.runs.by_link import enqueue_add
from vacancy_aggregator.runs.queue import queued_batches, queued_refreshes
from vacancy_aggregator.runs.refresh import enqueue_refresh, refresh_vacancy

pytestmark = pytest.mark.db

CONFIG = """\
keywords: [python]
sources:
  - {id: hh, platform: hh, name: hh.ru}
  - {id: hh_light, platform: hh, block_resources: true}
  - {id: tg, platform: telegram, url: "https://t.me/abcd_jobs"}
"""
SETTINGS = parse_config(CONFIG, Path("s.yaml")).settings
HH = "https://hh.ru/vacancy/123"
POST = "https://t.me/abcd_jobs/77"


class Fake(Connector):
    """Answers `fetch_one` from a dict by external id (or raises an error)."""

    platform = "fake"

    def __init__(self, pages: dict[str, NormalizedVacancy | Exception | None]) -> None:
        self.pages, self.asked, self.contexts = pages, [], []

    async def fetch(self, ctx):  # pragma: no cover - not used
        yield

    async def fetch_one(self, ctx, vacancy):
        self.asked.append(vacancy)
        self.contexts.append(ctx)
        page = self.pages.get(vacancy.external_id)
        if isinstance(page, Exception):
            raise page
        return page


def _hh(external_id: str = "123", title: str = "Python developer") -> NormalizedVacancy:
    return NormalizedVacancy(
        external_id=external_id,
        title=title,
        url=f"https://hh.ru/vacancy/{external_id}",
        description_text="Python, Django. Удалённо.",
        metadata={"company": "Acme"},
    )


async def _add(db, url: str, connectors: dict[str, Fake], source: str | None = None) -> Run:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        run_id = (await enqueue_add(s, url, source)).id
    await refresh_vacancy(  # the worker runs every one-vacancy run so
        run_id, SETTINGS, EnvSettings(), db, connector_factory=lambda p: connectors[p]
    )
    async with db() as s:
        return await s.get_one(Run, run_id)


async def _vacancy(db, vacancy_id: int | None) -> Vacancy:
    assert vacancy_id is not None
    async with db() as s:
        return await s.get_one(Vacancy, vacancy_id)


async def test_add_platform_page(db) -> None:
    hh = Fake({"123": _hh()})
    run = await _add(db, HH, {"hh": hh}, "hh_light")
    assert (run.status, run.error, run.created, run.trigger) == ("success", None, 1, "add_by_link")
    v = await _vacancy(db, run.vacancy_id)
    assert (v.source_id, v.external_id, v.url, v.followed_url) == ("manual", "hh:123", HH, HH)
    assert v.title == "Python developer"
    assert v.source_metadata["company"] == "Acme"
    assert v.source_metadata["work_format"] == ["remote"]  # extracted from the text
    assert v.raw["by_link"] == {"link": HH, "settings_source": "hh_light"}
    assert hh.asked[0].external_id == "123"
    assert hh.contexts[0].source.id == "hh_light"  # the chosen source's settings (§4.1)
    assert hh.contexts[0].block_resources is True

    again = await _add(db, "https://spb.hh.ru/vacancy/123?utm=x", {"hh": hh})
    assert (again.status, again.vacancy_id, again.created) == ("success", v.id, 0)
    assert len(hh.asked) == 1  # already there: not loaded again


async def test_default_settings_source(db) -> None:
    hh = Fake({"5": _hh("5")})
    run = await _add(db, "https://hh.ru/vacancy/5", {"hh": hh})
    assert hh.contexts[0].source.id == "hh"  # the first of the platform
    assert (await _vacancy(db, run.vacancy_id)).raw["by_link"]["settings_source"] == "hh"
    habr = Fake({"9": _hh("9")})
    run = await _add(db, "https://career.habr.com/vacancies/9", {"habr": habr})
    assert run.status == "success"
    assert habr.contexts[0].source.platform == "habr"  # no sources: the global settings
    assert (await _vacancy(db, run.vacancy_id)).raw["by_link"]["settings_source"] is None


async def test_errors_create_nothing(db) -> None:
    gone = await _add(db, HH, {"hh": Fake({"123": None})})
    assert (gone.status, gone.error, gone.vacancy_id) == (
        "failed",
        "вакансии нет на площадке",
        None,
    )
    unavailable = await _add(db, HH, {"hh": Fake({"123": UnavailableError("403")})})
    assert unavailable.status == "failed" and unavailable.vacancy_id is None
    captcha = await _add(db, HH, {"hh": Fake({"123": ConnectorError("hh: капча")})})
    assert (captcha.status, captcha.error) == ("failed", "hh: капча")
    async with db() as s:
        assert await s.scalar(select(Vacancy.id)) is None


async def test_existing_collected_vacancy(db) -> None:
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        collected = (await upsert_vacancy(s, "hh", _hh())).vacancy_id
    hh = Fake({"123": _hh()})
    run = await _add(db, HH, {"hh": hh})
    assert (run.status, run.vacancy_id, run.created) == ("success", collected, 0)
    assert hh.asked == []


async def test_collected_later_is_linked(db) -> None:
    run = await _add(db, HH, {"hh": Fake({"123": _hh()})})
    added = await _vacancy(db, run.vacancy_id)
    async with db.begin() as s:
        result = await upsert_vacancy(s, "hh", _hh(), dedup=SETTINGS.dedup)
        other = await upsert_vacancy(s, "hh", _hh("124", "Go developer"))
    collected = await _vacancy(db, result.vacancy_id)
    assert collected.group_id == added.group_id  # one position (§3.1)
    assert not collected.link_pending and not added.link_pending  # confirmed
    assert not result.auto_linked
    assert (await _vacancy(db, other.vacancy_id)).group_id != added.group_id

    # Unlinked by the user: the pair is not linked again.
    async with db.begin() as s:
        await groups.unlink(s, collected.id)
    async with db.begin() as s:
        assert not await link_same_page(s, collected.id)
    assert (await _vacancy(db, collected.id)).group_id != added.group_id


def _post(text: str, links: list[str]) -> NormalizedVacancy:
    return NormalizedVacancy(
        external_id="77",
        title="Пост",
        url=POST,
        description_text=text,
        metadata={"tg.channel": "@abcd_jobs", "tg.links": links},
    )


async def test_add_post_following_its_link(db) -> None:
    tg = Fake({"77": _post("Вакансия: https://hh.ru/vacancy/555", ["https://hh.ru/vacancy/555"])})
    hh = Fake({"555": _hh("555", "Senior Python")})
    run = await _add(db, "https://t.me/s/ABCD_jobs/77", {"telegram": tg, "hh": hh})
    assert (run.status, run.error) == ("success", None)
    v = await _vacancy(db, run.vacancy_id)
    assert (v.external_id, v.url) == ("telegram:abcd_jobs/77", "https://t.me/ABCD_jobs/77")
    assert (v.title, v.followed_url) == ("Senior Python", "https://hh.ru/vacancy/555")
    assert v.raw["post"]["description_text"].startswith("Вакансия")
    ctx = tg.contexts[0]
    assert (ctx.source.id, ctx.source.url) == ("tg", "https://t.me/ABCD_jobs")  # the chat's own

    # The channel's source collects the same post: one position.
    async with db.begin() as s:
        result = await upsert_vacancy(s, "tg", _post("Вакансия", []))
    assert (await _vacancy(db, result.vacancy_id)).group_id == v.group_id


async def test_add_post_without_platform_link(db) -> None:
    tg = Fake({"8": _post("Python разработчик, пишите @hr", [])})
    tg.pages["8"].external_id = "8"  # type: ignore[union-attr]
    run = await _add(db, "https://t.me/other_chan/8", {"telegram": tg})
    v = await _vacancy(db, run.vacancy_id)
    assert (v.external_id, v.followed_url, v.title) == ("telegram:other_chan/8", None, "Пост")
    assert tg.contexts[0].source.url == "https://t.me/other_chan"  # tg's settings, its chat
    gone = await _add(db, "https://t.me/other_chan/9", {"telegram": tg})
    assert (gone.status, gone.error) == ("failed", "поста нет")


async def test_post_link_fails_to_open(db) -> None:
    tg = Fake({"77": _post("https://hh.ru/vacancy/555", ["https://hh.ru/vacancy/555"])})
    hh = Fake({"555": ConnectorError("hh: капча")})
    run = await _add(db, POST, {"telegram": tg, "hh": hh})
    assert run.status == "partial"
    assert "hh: капча" in (run.error or "")
    v = await _vacancy(db, run.vacancy_id)
    assert (v.title, v.followed_url) == ("Пост", None)  # the post's data is kept


async def test_refresh_added_vacancy(db) -> None:
    run = await _add(db, HH, {"hh": Fake({"123": _hh()})}, "hh_light")
    async with db.begin() as s:
        v = await s.get_one(Vacancy, run.vacancy_id)
        v.manual_metadata = {"company": "Mine"}
        position_sync.touch(s, v)
        await position_sync.apply(s)
        refresh = await enqueue_refresh(s, v, SETTINGS)
        assert (refresh.link, refresh.link_source) == (HH, "hh_light")
        assert await queued_refreshes(s) == [refresh.id]
        assert await queued_batches(s) == {}  # not a run of the source
        refresh_id = refresh.id
    hh = Fake({"123": _hh(title="Python developer (new)")})
    await refresh_vacancy(refresh_id, SETTINGS, EnvSettings(), db, connector_factory=lambda _: hh)
    v = await _vacancy(db, run.vacancy_id)
    assert (v.title, v.manual_metadata, v.external_id) == (
        "Python developer (new)",
        {"company": "Mine"},
        "hh:123",
    )
    assert hh.contexts[0].source.id == "hh_light"

    async with db.begin() as s:
        refresh_id = (await enqueue_refresh(s, await s.get_one(Vacancy, v.id), SETTINGS)).id
    await refresh_vacancy(
        refresh_id, SETTINGS, EnvSettings(), db, connector_factory=lambda _: Fake({})
    )
    assert (await _vacancy(db, v.id)).is_archived
    async with db() as s:
        assert (await s.get_one(Run, refresh_id)).vacancy_id == v.id


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession], tmp_path: Path
) -> AsyncIterator[httpx.AsyncClient]:
    path = tmp_path / "settings.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    store = ConfigStore(path)

    async def session() -> AsyncIterator[AsyncSession]:
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    async with db.begin() as s:
        await sync_sources(s, store.settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_api(client: httpx.AsyncClient, db) -> None:
    r = await client.get(
        "/api/vacancies/by-link/check", params={"url": "https://spb.hh.ru/vacancy/123"}
    )
    assert r.json() == {
        "platform": "hh",
        "url": HH,
        "chat": None,
        "sources": [{"id": "hh", "name": "hh.ru"}, {"id": "hh_light", "name": "hh_light"}],
        "existing": None,
        "error": None,
    }
    r = await client.get("/api/vacancies/by-link/check", params={"url": POST})
    assert (r.json()["platform"], r.json()["chat"]) == ("telegram", "@abcd_jobs")
    assert [s["id"] for s in r.json()["sources"]] == ["tg"]
    r = await client.get("/api/vacancies/by-link/check", params={"url": "https://example.com/1"})
    assert r.json()["platform"] is None

    r = await client.post("/api/vacancies/by-link", json={"url": "https://example.com/1"})
    assert r.status_code == 422
    r = await client.post("/api/vacancies/by-link", json={"url": HH, "settings_source": "tg"})
    assert r.status_code == 422
    r = await client.post("/api/vacancies/by-link", json={"url": HH, "settings_source": "hh_light"})
    run = r.json()["run"]
    assert (run["status"], run["trigger"], r.json()["existing"]) == ("queued", "add_by_link", None)
    again = await client.post("/api/vacancies/by-link", json={"url": HH})
    assert again.json()["run"]["id"] == run["id"]  # the same queued run

    await refresh_vacancy(
        run["id"], SETTINGS, EnvSettings(), db, connector_factory=lambda _: Fake({"123": _hh()})
    )
    vacancy_id = (await client.get(f"/api/runs/{run['id']}")).json()["vacancy_id"]
    r = await client.post("/api/vacancies/by-link", json={"url": HH})
    assert r.json() == {"run": None, "existing": vacancy_id}
    assert (await client.get(f"/api/vacancies/{vacancy_id}")).json()["added_by_link"] is True
    card = (await client.get(f"/api/vacancies/{vacancy_id}")).json()
    assert card["creation_method"] == "by_link"
    change = await client.patch(f"/api/vacancies/{vacancy_id}/source", json={"source_id": "tg"})
    assert change.status_code == 422
    r = await client.post(f"/api/vacancies/{vacancy_id}/refresh")
    assert r.status_code == 202  # refreshable, unlike manual ones created from scratch
