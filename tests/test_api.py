"""HTTP API against Postgres (spec §5.3, §5.4, §7, §8)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_session, get_store
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.similarity.search import index_vacancy

pytestmark = pytest.mark.db

SETTINGS = """\
# comment kept
keywords: [python]
dedup:
  similarity_threshold: 0.3  # threshold
sources:
  - {id: hh, platform: hh, name: hh.ru}
  - {id: tg, platform: telegram, url: "https://t.me/abcd_jobs"}
"""
T0 = datetime(2026, 10, 1, tzinfo=UTC)


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession], tmp_path: Path
) -> AsyncIterator[httpx.AsyncClient]:
    path = tmp_path / "settings.yaml"
    path.write_text(SETTINGS, encoding="utf-8")
    store = ConfigStore(path)

    async def session() -> AsyncIterator[AsyncSession]:
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_store] = lambda: store
    async with db.begin() as s:
        await sync_sources(s, store.settings)
        for i, (source, title, text, md) in enumerate(
            [
                (
                    "hh",
                    "Senior Python Developer",
                    "Django, PostgreSQL, удалённо",
                    {
                        "company": "Acme",
                        "work_format": ["remote"],
                        "seniority": "senior",
                        "salary_from": 3000,
                        "salary_currency": "USD",
                        "experience_min": 5,
                        "skills": [{"name": "Python", "min_years": 3}, {"name": "Django"}],
                        "specialization": ["Backend"],
                    },
                ),
                (
                    "tg",
                    "Senior Python Developer",
                    "Django, PostgreSQL, удалённо. Пишите @hr",
                    {"contacts": ["@hr"]},
                ),
                (
                    "hh",
                    "Java разработчик",
                    "Spring, офис в Минске",
                    {
                        "company": "Globex",
                        "work_format": ["office"],
                        "english_level": "B2",
                        "experience_min": 1,
                        "skills": [{"name": "Java"}],
                    },
                ),
                ("tg", "Старый Python стажёр", "обучение", {}),
            ]
        ):
            s.add(
                Vacancy(
                    source_id=source,
                    external_id=str(i),
                    title=title,
                    description_text=text,
                    source_metadata=md,
                    published_at=T0 - timedelta(days=i * 10),
                )
            )
        await s.flush()
        for vacancy_id in await s.scalars(select(Vacancy.id)):
            await index_vacancy(s, vacancy_id)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def ids(client: httpx.AsyncClient, **params) -> list[str]:
    r = await client.get("/api/vacancies", params=params)
    assert r.status_code == 200, r.text
    return [i["title"] + "@" + i["source_id"] for i in r.json()["items"]]


async def vid(client: httpx.AsyncClient, title: str, source: str) -> int:
    r = await client.get("/api/vacancies", params={"source_id": source, "limit": 100})
    return next(i["id"] for i in r.json()["items"] if i["title"] == title)


async def test_feed_filters_search_and_paging(client) -> None:
    assert len(await ids(client)) == 4
    assert await ids(client, source_id="hh") == [
        "Senior Python Developer@hh",
        "Java разработчик@hh",
    ]
    assert await ids(client, work_format="remote") == ["Senior Python Developer@hh"]
    assert await ids(client, english_min="B1") == ["Java разработчик@hh"]
    assert await ids(client, salary_min=2000, currency="USD") == ["Senior Python Developer@hh"]
    assert await ids(client, has_contacts="true") == ["Senior Python Developer@tg"]
    assert await ids(client, company="acm") == ["Senior Python Developer@hh"]
    assert await ids(client, q="разработчика") == ["Java разработчик@hh"]
    assert set(await ids(client, q="python -стажёр")) == {
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
    }
    assert await ids(client, skills=["Django", "Go"]) == ["Senior Python Developer@hh"]
    assert await ids(client, specialization="Backend") == ["Senior Python Developer@hh"]
    assert await ids(client, experience_min=2) == ["Senior Python Developer@hh"]
    assert await ids(client, experience_max=3) == ["Java разработчик@hh"]
    assert await ids(client, experience_min=1, experience_max=5) == [
        "Senior Python Developer@hh",
        "Java разработчик@hh",
    ]
    facets = (await client.get("/api/metadata/facets")).json()["values"]
    assert dict(map(tuple, facets["skills"])) == {"Python": 1, "Django": 1, "Java": 1}
    r = await client.get("/api/vacancies", params={"q": "python AND ("})
    assert r.status_code == 422 and "поисковом запросе" in r.json()["detail"]

    first = (await client.get("/api/vacancies", params={"limit": 3})).json()
    assert first["total"] == 4 and first["next_cursor"]
    second = (
        await client.get("/api/vacancies", params={"limit": 3, "cursor": first["next_cursor"]})
    ).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert {i["id"] for i in first["items"]}.isdisjoint({i["id"] for i in second["items"]})


async def test_metadata_overrides(client) -> None:
    v = await vid(client, "Senior Python Developer", "hh")
    r = await client.patch(
        f"/api/vacancies/{v}/metadata",
        json={"set": {"company": "Acme Corp", "salary_from": None, "my.note": "звонили"}},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["metadata"]["company"] == "Acme Corp"
    assert d["metadata"]["salary_from"] is None
    assert d["source_metadata"]["company"] == "Acme"
    assert d["has_overrides"]

    d = (await client.delete(f"/api/vacancies/{v}/metadata/company")).json()
    assert d["metadata"]["company"] == "Acme"

    d = (
        await client.patch(f"/api/vacancies/{v}/metadata", json={"set": {"title": "Мой заголовок"}})
    ).json()
    assert d["title"] == "Мой заголовок" and d["platform_title"] == "Senior Python Developer"

    bad = await client.patch(
        f"/api/vacancies/{v}/metadata", json={"set": {"work_format": ["space"]}}
    )
    assert bad.status_code == 422
    assert (await client.get("/api/vacancies", params={"only_overrides": "true"})).json()[
        "total"
    ] == 1


async def test_similar_link_dedup_unlink(client) -> None:
    a = await vid(client, "Senior Python Developer", "hh")
    b = await vid(client, "Senior Python Developer", "tg")
    similar = (await client.get(f"/api/vacancies/{a}/similar")).json()
    assert similar[0]["vacancy"]["id"] == b and similar[0]["similarity"] > 0.5
    scores = [s["similarity"] for s in similar]
    assert scores == sorted(scores, reverse=True)
    assert all(s >= 0.3 for s in scores)
    assert (
        await client.get(f"/api/vacancies/{a}/similar", params={"threshold": 0.99})
    ).json() == []

    d = (await client.post(f"/api/vacancies/{a}/links", json={"other_id": b})).json()
    assert d["group_size"] == 2 and {m["id"] for m in d["group"]} == {a, b}
    assert len(await ids(client)) == 3  # common feed shows the group once
    assert len(await ids(client, source_id="tg")) == 2  # source feeds show members
    after = (await client.get(f"/api/vacancies/{a}/similar")).json()
    assert b not in {s["vacancy"]["id"] for s in after}  # group members are not suggested

    d = (await client.post(f"/api/groups/{d['group_id']}/canonical", json={"other_id": b})).json()
    assert d["is_canonical"] and d["id"] == b
    d = (await client.delete(f"/api/vacancies/{a}/group")).json()
    assert d["group_id"] is None
    assert len(await ids(client)) == 4  # group of one dissolved


async def test_delete_exclusions_bulk(client) -> None:
    v = await vid(client, "Java разработчик", "hh")
    assert (await client.delete(f"/api/vacancies/{v}")).status_code == 204
    excl = (await client.get("/api/exclusions")).json()
    assert excl["total"] == 1 and excl["items"][0]["title"] == "Java разработчик"
    assert excl["items"][0]["company"] == "Globex"

    old = {"filters": {"published_to": (T0 - timedelta(days=15)).isoformat()}}
    assert (await client.post("/api/vacancies/delete", json={**old, "dry_run": True})).json() == {
        "count": 1
    }
    assert len(await ids(client)) == 3
    assert (await client.post("/api/vacancies/delete", json={**old, "dry_run": False})).json() == {
        "count": 1
    }
    assert len(await ids(client)) == 2

    excl = (await client.get("/api/exclusions", params={"q": "java"})).json()
    r = await client.post("/api/exclusions/delete", json={"ids": [excl["items"][0]["id"]]})
    assert r.json() == {"count": 1}
    assert (await client.get("/api/exclusions")).json()["total"] == 1


async def test_sources_and_runs(client) -> None:
    sources = (await client.get("/api/sources")).json()
    assert [(s["id"], s["total"], s["running"]) for s in sources] == [
        ("hh", 2, False),
        ("tg", 2, False),
    ]
    r = (await client.post("/api/runs", json={})).json()
    assert sorted(r["queued"]) == ["hh", "tg"]
    r = (await client.post("/api/sources/hh/runs")).json()
    assert r["queued"] == [] and r["busy"] == ["hh"]
    assert (await client.post("/api/sources/nope/runs")).status_code == 404
    runs = (await client.get("/api/runs")).json()
    assert {x["status"] for x in runs} == {"queued"}
    assert all(s["running"] for s in (await client.get("/api/sources")).json())


async def test_settings_roundtrip(client) -> None:
    s = (await client.get("/api/settings")).json()
    assert s["document"]["dedup"] == {"similarity_threshold": 0.3}
    assert s["effective"]["dedup"]["max_candidates"] == 20
    doc = s["document"]
    doc["keywords"].append("django")
    doc["sources"].append({"id": "rvc", "platform": "rvc"})
    r = await client.put("/api/settings", json={"document": doc})
    assert r.status_code == 200, r.text
    raw = r.json()["raw"]
    assert "# comment kept" in raw and "# threshold" in raw and "django" in raw
    assert [x["id"] for x in (await client.get("/api/sources")).json()] == ["hh", "tg", "rvc"]

    doc["default_schedule"] = "never"
    r = await client.put("/api/settings", json={"document": doc})
    assert r.status_code == 422 and "default_schedule" in str(r.json()["detail"]["errors"])
    r = await client.put("/api/settings/raw", json={"text": "keywords: [\n"})
    assert r.status_code == 422
    assert "django" in client.store.raw()


async def test_seen_marks(client) -> None:
    assert all(i["is_new"] for i in (await client.get("/api/vacancies")).json()["items"])
    assert (await client.post("/api/feeds/all/seen")).status_code == 204
    assert not any(i["is_new"] for i in (await client.get("/api/vacancies")).json()["items"])
    assert [s["new_count"] for s in (await client.get("/api/sources")).json()] == [2, 2]


async def test_stale_settings_are_not_saved(client) -> None:
    loaded = (await client.get("/api/settings")).json()
    client.store.save_raw(client.store.raw() + "# edited by hand\n")  # someone edits the file
    r = await client.put(
        "/api/settings", json={"document": loaded["document"], "version": loaded["version"]}
    )
    assert r.status_code == 409 and r.json()["detail"]["stale"] is True
    r = await client.put(
        "/api/settings/raw", json={"text": loaded["raw"], "version": loaded["version"]}
    )
    assert r.status_code == 409
    assert "# edited by hand" in client.store.raw()

    fresh = (await client.get("/api/settings")).json()
    r = await client.put(
        "/api/settings", json={"document": fresh["document"], "version": fresh["version"]}
    )
    assert r.status_code == 200


async def test_manual_vacancy(client) -> None:
    r = await client.post(
        "/api/vacancies",
        json={
            "title": "  Backend Python (из рассылки)  ",
            "url": "https://example.com/job",
            "description_text": "Удалённо, пишите @recruiter",
            "metadata": {"company": "Initech", "skills": [{"name": "Python", "min_years": 2}]},
        },
    )
    assert r.status_code == 201, r.text
    v = r.json()
    assert (v["source_id"], v["title"]) == ("manual", "Backend Python (из рассылки)")
    assert v["source_metadata"]["company"] == "Initech" and v["manual_metadata"] == {}
    assert v["metadata"]["contacts"] == ["@recruiter"]  # the extractor fills empty fields
    assert v["metadata_origin"]["contacts"] == "extracted"
    assert await ids(client, source_id="manual") == ["Backend Python (из рассылки)@manual"]

    sources = {s["id"]: s for s in (await client.get("/api/sources")).json()}
    assert sources["manual"]["platform"] == "manual" and sources["manual"]["total"] == 1
    assert (await client.post("/api/sources/manual/runs")).status_code == 404

    bad = await client.post("/api/vacancies", json={"title": "x", "metadata": {"skills": ["Go"]}})
    assert bad.status_code == 422
    assert (await client.post("/api/vacancies", json={"title": " "})).status_code == 422

    assert (await client.delete(f"/api/vacancies/{v['id']}")).status_code == 204
    assert (await client.get("/api/exclusions")).json()["total"] == 0  # never collected again


def test_manual_source_id_is_reserved() -> None:
    from vacancy_aggregator.config import ConfigError, parse_config

    with pytest.raises(ConfigError, match="reserved"):
        parse_config("keywords: [x]\nsources: [{id: manual, platform: rvc}]", Path("s.yaml"))
