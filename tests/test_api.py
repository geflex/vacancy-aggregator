"""HTTP API against Postgres (spec §5.3, §5.4, §7, §8)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_resumes, get_session, get_store
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import Vacancy, VacancyGroup
from vacancy_aggregator.domain import groups, position_sync
from vacancy_aggregator.domain.applications import ResumeStore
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
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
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
            position_sync.new_vacancy(
                s,
                Vacancy(
                    source_id=source,
                    external_id=str(i),
                    title=title,
                    description_text=text,
                    source_metadata=md,
                    published_at=T0 - timedelta(days=i * 10),
                    first_published_at=T0 - timedelta(days=i * 10),
                    last_published_at=T0 - timedelta(days=i * 10),
                ),
            )
        await position_sync.apply(s)
        for vacancy_id in await s.scalars(select(Vacancy.id)):
            await index_vacancy(s, vacancy_id)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        c.store = store  # type: ignore[attr-defined]
        c.uploads = tmp_path / "uploads"  # type: ignore[attr-defined]
        yield c


async def ids(client: httpx.AsyncClient, **params) -> list[str]:
    r = await client.get("/api/vacancies", params=params)
    assert r.status_code == 200, r.text
    return [i["title"] + "@" + i["source_id"] for i in r.json()["items"]]


async def company(client: httpx.AsyncClient, name: str) -> int:
    """The id of a company of the registry: the feed filters by it (spec 021 §4.1)."""
    r = await client.get("/api/companies")
    return next(c["id"] for c in r.json() if c["name"] == name)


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
    acme, globex = await company(client, "Acme"), await company(client, "Globex")
    assert await ids(client, company=acme) == ["Senior Python Developer@hh"]
    assert await ids(client, company=0) == []
    assert await ids(client, company=[acme, globex]) == [
        "Senior Python Developer@hh",
        "Java разработчик@hh",
    ]
    assert await ids(client, q="разработчика") == ["Java разработчик@hh"]
    assert set(await ids(client, q="python -стажёр")) == {
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
    }
    # Where to search (B73): the title, the text or both; the company is not searched.
    assert len(await ids(client, q="django")) == 2
    assert await ids(client, q="django", q_in="title") == []
    assert len(await ids(client, q="django", q_in="text")) == 2
    assert await ids(client, q="разработчик", q_in="title") == ["Java разработчик@hh"]
    assert await ids(client, q="разработчик", q_in="text") == []
    # `"exact"` — no word forms, within the chosen fields (§8.2).
    assert await ids(client, q='"разработчика"') == []
    assert await ids(client, q='"РАЗРАБОТЧИК"', q_in="title") == ["Java разработчик@hh"]
    assert await ids(client, q='"разработчик"', q_in="text") == []
    assert len(await ids(client, q='"django, postgresql"', q_in="text")) == 2
    assert await ids(client, q="'разработчика'") == ["Java разработчик@hh"]
    assert set(await ids(client, q="-удалённо", q_in="text")) == {
        "Java разработчик@hh",
        "Старый Python стажёр@tg",
    }
    assert await ids(client, q="acme") == []
    r = await client.get(
        "/api/vacancies", params={"q": "python", "sort": "relevance", "q_in": "title"}
    )
    assert r.status_code == 200 and len(r.json()["items"]) == 3
    assert (await client.get("/api/vacancies", params={"q_in": "company"})).status_code == 422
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
    newest = [i["id"] for i in first["items"] + second["items"]]
    up = (await client.get("/api/vacancies", params={"limit": 3, "order": "asc"})).json()
    tail = await client.get(
        "/api/vacancies", params={"limit": 3, "order": "asc", "cursor": up["next_cursor"]}
    )
    assert [i["id"] for i in up["items"] + tail.json()["items"]] == newest[::-1]


async def test_facets_list_every_skill_and_tag(client, db, monkeypatch) -> None:
    """Rare skills and tags stay selectable: the facet limit does not cut them (spec §8.2)."""
    async with db.begin() as s:
        tagged = Vacancy(
            source_id="hh",
            external_id="tagged",
            title="Tagged",
            description_text="text",
            source_metadata={"tags": ["a", "b"]},
        )
        position_sync.new_vacancy(s, tagged)
        await position_sync.apply(s)
        await index_vacancy(s, tagged.id)
    monkeypatch.setattr("vacancy_aggregator.api.routes.meta._CACHE", {})
    monkeypatch.setattr("vacancy_aggregator.domain.facets.FACET_LIMIT", 1)
    facets = (await client.get("/api/metadata/facets")).json()["values"]
    assert {name for name, _ in facets["skills"]} == {"Python", "Django", "Java"}
    assert {name for name, _ in facets["tags"]} == {"a", "b"}
    assert len(facets["work_format"]) == 1  # the others are still limited


async def test_contacts_filter(client, db, monkeypatch) -> None:
    """Contact values and the modes «есть», «нет», «почта», «только почта» (spec §8.2, #188)."""
    async with db.begin() as s:
        for external_id, contacts in {
            "contacts-only-mail": ["hr@acme.ru"],
            "contacts-mail-and-telegram": ["HR@acme.ru", "@acme_hr"],
            "contacts-phone": ["+7 999 123-45-67"],
            "contacts-none": ["  "],  # blank is not a contact
        }.items():
            position_sync.new_vacancy(
                s,
                Vacancy(
                    source_id="hh",
                    external_id=external_id,
                    title=external_id,
                    description_text="text",
                    source_metadata={"contacts": contacts} if contacts else {},
                ),
            )
        await position_sync.apply(s)
    only_mail, mail_tg = "contacts-only-mail@hh", "contacts-mail-and-telegram@hh"
    phone, none = "contacts-phone@hh", "contacts-none@hh"
    assert set(await ids(client, contacts="hr@acme.ru")) == {only_mail, mail_tg}
    assert set(await ids(client, contacts=" HR@ACME.RU ")) == {only_mail, mail_tg}
    assert set(await ids(client, contacts_email="any")) == {only_mail, mail_tg}
    assert await ids(client, contacts_email="only") == [only_mail]
    assert set(await ids(client, contacts_email="other")) == {
        mail_tg,
        phone,
        "Senior Python Developer@tg",
    }
    assert set(await ids(client, has_contacts="true")) == {
        only_mail,
        mail_tg,
        phone,
        "Senior Python Developer@tg",
    }
    assert set(await ids(client, has_contacts="false")) == {
        none,
        "Senior Python Developer@hh",
        "Java разработчик@hh",
        "Старый Python стажёр@tg",
    }
    everything = set(await ids(client))
    without_only_mail = set(await ids(client, exclude="contacts", contacts_email="only"))
    assert without_only_mail == everything - {only_mail}
    without_other = set(await ids(client, exclude="contacts", contacts_email="other"))
    assert without_other == everything - {mail_tg, phone, "Senior Python Developer@tg"}
    assert set(await ids(client, exclude="contacts", has_contacts="true")) == set(
        await ids(client, has_contacts="false")
    )
    monkeypatch.setattr("vacancy_aggregator.api.routes.meta._CACHE", {})
    facets = (await client.get("/api/metadata/facets")).json()["values"]["contacts"]
    assert dict(map(tuple, facets))["+7 999 123-45-67"] == 1


async def test_missing_field_filters(client) -> None:
    no_company = ["Senior Python Developer@tg", "Старый Python стажёр@tg"]
    assert await ids(client, missing="company") == no_company
    acme = await company(client, "Acme")
    assert await ids(client, missing="company", company=acme) == [  # a list field: ORed
        "Senior Python Developer@hh",
        *no_company,
    ]
    assert await ids(client, missing="salary") == [
        "Senior Python Developer@tg",
        "Java разработчик@hh",
        "Старый Python стажёр@tg",
    ]
    # A list field ORs «не задано» with the selected values.
    assert await ids(client, missing="work_format", work_format="remote") == [
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
        "Старый Python стажёр@tg",
    ]
    py = await vid(client, "Senior Python Developer", "hh")
    await client.patch(f"/api/vacancies/{py}/metadata", json={"set": {"skills": []}})
    assert "Senior Python Developer@hh" in await ids(client, missing="skills")
    assert await ids(client, missing=["published_at", "company"]) == []
    assert len(await ids(client, missing="priority")) == 4
    r = await client.get("/api/vacancies", params={"missing": "nope"})
    assert r.status_code == 422


async def test_exclude_list_filters(client) -> None:
    py = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    # The place follows a manual location (spec 022 §3.3).
    for v, location in ((py, ["Москва"]), (java, ["Россия", "Минск"])):
        r = await client.patch(f"/api/vacancies/{v}/metadata", json={"set": {"location": location}})
        assert r.status_code == 200, r.text
    assert r.json()["metadata"]["place"] == ["Россия", "Минск"]
    tg = ["Senior Python Developer@tg", "Старый Python стажёр@tg"]
    not_py = ["Senior Python Developer@tg", "Java разработчик@hh", "Старый Python стажёр@tg"]
    russia = {"place": "Россия", "exclude": "place"}  # Москва is in Россия
    assert await ids(client, **russia) == tg  # without a place: passes
    assert await ids(client, place="Беларусь", exclude="place") == [
        "Senior Python Developer@hh",
        *tg,
    ]
    assert await ids(client, **russia, missing="place") == []
    assert await ids(client, missing="place", exclude="place") == [
        "Senior Python Developer@hh",
        "Java разработчик@hh",
    ]
    r = await client.get("/api/vacancies", params={"place": "Россия", "strict": "place"})
    assert r.status_code == 422  # no «строго» (spec 022 §4.1)
    assert await ids(client, company=await company(client, "Acme"), exclude="company") == not_py
    assert await ids(client, skills="Django", exclude="skills") == not_py
    await client.patch(f"/api/vacancies/{py}", json={"priority": 5})
    assert len(await ids(client, priority=5, exclude="priority")) == 3
    r = await client.get("/api/vacancies", params={"exclude": "q"})
    assert r.status_code == 422


async def test_strict_list_filters(client) -> None:
    py = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    for v, formats in ((java, ["office", "hybrid"]), (py, ["office"])):
        r = await client.patch(
            f"/api/vacancies/{v}/metadata", json={"set": {"work_format": formats}}
        )
        assert r.status_code == 200, r.text
    office = {"work_format": "office"}
    assert await ids(client, **office) == ["Senior Python Developer@hh", "Java разработчик@hh"]
    assert await ids(client, **office, strict="work_format") == ["Senior Python Developer@hh"]
    both = {"work_format": ["hybrid", "office"], "strict": "work_format"}
    assert await ids(client, **both) == ["Java разработчик@hh"]
    # «не задано» is ORed in, not part of the set.
    assert await ids(client, **office, strict="work_format", missing="work_format") == [
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
        "Старый Python стажёр@tg",
    ]
    assert await ids(client, skills="Python", strict="skills") == []
    assert await ids(client, skills=["Django", "Python"], strict="skills") == [
        "Senior Python Developer@hh"
    ]
    assert await ids(client, seniority="senior", strict="seniority") == [
        "Senior Python Developer@hh"
    ]
    r = await client.get("/api/vacancies", params={"strict": "priority"})
    assert r.status_code == 422


async def test_confirmed_filters(client, db: async_sessionmaker[AsyncSession]) -> None:
    py = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    async with db.begin() as s:  # Acme's company and Globex's format are extracted from text
        for v, origin in ((py, {"company": "extracted"}), (java, {"work_format": "extracted"})):
            vacancy = await s.get(Vacancy, v)
            assert vacancy is not None
            vacancy.metadata_origin = {
                **dict.fromkeys(vacancy.source_metadata, "platform"),
                **origin,
            }
            position_sync.touch(s, vacancy)
        await position_sync.apply(s)
    acme, globex = await company(client, "Acme"), await company(client, "Globex")
    assert await ids(client, company=acme) == ["Senior Python Developer@hh"]
    assert await ids(client, company=acme, confirmed="company") == []
    # «исключить» drops only confirmed values: the unconfirmed one stays.
    assert await ids(client, company=[acme, globex], exclude="company", confirmed="company") == [
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
        "Старый Python стажёр@tg",
    ]
    assert await ids(client, work_format="office", confirmed="work_format") == []
    assert (
        await ids(client, work_format="office", strict="work_format", confirmed="work_format") == []
    )
    # «не задано» stays on the effective value.
    assert "Senior Python Developer@hh" not in await ids(
        client, missing="company", confirmed="company"
    )
    # Unaffected fields keep matching; a confirmed (overridden) value matches.
    assert await ids(client, salary_min=1000, confirmed="salary") == ["Senior Python Developer@hh"]
    r = await client.patch(f"/api/vacancies/{py}/metadata", json={"set": {"company": "Acme"}})
    assert r.status_code == 200, r.text
    assert await ids(client, company=acme, confirmed="company") == ["Senior Python Developer@hh"]
    r = await client.get("/api/vacancies", params={"confirmed": "priority"})
    assert r.status_code == 422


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
    members = {m["id"]: m for m in d["group"]}
    assert (members[a]["company"], members[a]["hidden"]) == ("Acme", False)
    assert (members[b]["company"], members[b]["location"]) == (None, [])
    assert len(await ids(client)) == 3  # common feed shows the group once
    assert len(await ids(client, source_id="tg")) == 2  # source feeds show members
    assert await ids(client, linked="true") == ["Senior Python Developer@hh"]  # once, canonical
    assert len(await ids(client, linked="true", source_id="tg")) == 1
    assert len(await ids(client, linked="false")) == 2
    after = (await client.get(f"/api/vacancies/{a}/similar")).json()
    assert b not in {s["vacancy"]["id"] for s in after}  # group members are not suggested

    d = (await client.post(f"/api/groups/{d['group_id']}/canonical", json={"other_id": b})).json()
    assert d["is_canonical"] and d["id"] == b
    d = (await client.delete(f"/api/vacancies/{a}/group")).json()
    assert d["group_size"] == 1
    assert len(await ids(client)) == 4  # group of one dissolved


async def test_position_source_filter(client) -> None:
    """The sources of the position's vacancies (spec §8.2, #229)."""
    a = await vid(client, "Senior Python Developer", "hh")
    b = await vid(client, "Senior Python Developer", "tg")
    await client.post(f"/api/vacancies/{a}/links", json={"other_id": b})

    # Any selected source, over every vacancy of the group; the position is shown once.
    assert set(await ids(client, group_source="tg")) == {
        "Senior Python Developer@hh",
        "Старый Python стажёр@tg",
    }
    assert set(await ids(client, group_source="hh")) == {
        "Senior Python Developer@hh",
        "Java разработчик@hh",
    }
    # «Строго» — the source set of the group is exactly the selected one.
    assert await ids(client, group_source="tg", strict="group_source") == [
        "Старый Python стажёр@tg"
    ]
    assert await ids(client, group_source=["hh", "tg"], strict="group_source") == [
        "Senior Python Developer@hh"
    ]
    # «Исключить» — no vacancy of the selected source in the group, alone or linked.
    assert await ids(client, group_source="tg", exclude="group_source") == ["Java разработчик@hh"]
    # «Строго» + «исключить» hides only the exact set (spec §8.2).
    assert set(
        await ids(client, group_source="hh", strict="group_source", exclude="group_source")
    ) == {"Senior Python Developer@hh", "Старый Python стажёр@tg"}
    # Source feeds show every member; the filter still looks at the whole group.
    assert await ids(client, source_id="tg", group_source="hh") == ["Senior Python Developer@tg"]
    assert await ids(client, source_id="tg", group_source="tg", exclude="group_source") == []


async def test_duplicates_candidates(client, db: async_sessionmaker[AsyncSession]) -> None:
    """The duplicates tab and its counters (spec 042 §3.4, §4, §6)."""
    py = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    async with db.begin() as s:
        for external_id, title, md in [
            (
                "backend",
                "Backend Engineer",
                {
                    "company": "Acme",
                    "seniority": "senior",
                    "specialization": ["Backend"],
                    "skills": [
                        {"name": "Python", "min_years": 3},
                        {"name": "Django"},
                        {"name": "FastAPI"},
                    ],
                },
            ),
            (
                "manager",
                "Офис-менеджер",
                {"company": "Acme", "seniority": "junior", "specialization": ["Management"]},
            ),
        ]:
            position_sync.new_vacancy(
                s,
                Vacancy(
                    source_id="hh",
                    external_id=external_id,
                    title=title,
                    description_text="",
                    source_metadata=md,
                ),
            )
        await position_sync.apply(s)
    backend = await vid(client, "Backend Engineer", "hh")
    manager = await vid(client, "Офис-менеджер", "hh")

    async def duplicates(**params) -> dict:
        r = await client.get(f"/api/vacancies/{py}/duplicates", params=params)
        assert r.status_code == 200, r.text
        return r.json()

    data = await duplicates()
    assert data["counts"] == {"linked": 0, "pending": 0, "text": 1, "skills": 1}
    assert [s["vacancy"]["id"] for s in data["text"]] == [tg]
    assert data["text_stale"] is True  # the pairs were never stored for these settings
    (skill,) = data["skills"]
    assert skill["vacancy"]["id"] == backend
    assert skill["similarity"] == 0.8  # 2 * 2 / (2 + 3)
    assert skill["common"] == ["Python", "Django"]

    # The threshold of the text block only affects the text list.
    data = await duplicates(text_threshold=0.99)
    assert data["counts"]["text"] == 0 and data["text"] == []
    assert data["counts"]["skills"] == 1

    # Threshold 0: all unlinked vacancies of the company, even ones without skills.
    data = await duplicates(skills_threshold=0)
    assert {s["vacancy"]["id"] for s in data["skills"]} == {backend, manager}
    assert {s["vacancy"]["id"]: s["similarity"] for s in data["skills"]}[manager] == 0

    # Grade and role checkboxes drop a candidate only when both sides have the value.
    data = await duplicates(skills_threshold=0, skip_other_grade=True, skip_other_role=True)
    assert [s["vacancy"]["id"] for s in data["skills"]] == [backend]

    # Archived candidates stay, with the mark.
    async with db.begin() as s:
        await s.execute(update(Vacancy).where(Vacancy.id == backend).values(is_archived=True))
    data = await duplicates()
    assert data["skills"][0]["vacancy"]["is_archived"] is True

    # «Не дубль» hides the pair from the lists and counters; a manual link still works.
    await client.post(f"/api/vacancies/{py}/links", json={"other_id": tg})
    rejected = (await client.post(f"/api/vacancies/{tg}/link/reject")).json()
    assert rejected["group_size"] == 1
    data = await duplicates()
    assert data["counts"]["text"] == 0 and tg not in {s["vacancy"]["id"] for s in data["text"]}
    assert (await duplicates(text_threshold=0.1))["counts"]["text"] == 0
    r = await client.post(f"/api/vacancies/{py}/links", json={"other_id": tg})
    assert r.status_code == 200 and r.json()["group_size"] == 2
    data = await duplicates()
    assert data["counts"]["linked"] == 1 and data["counts"]["text"] == 0

    assert (await client.get("/api/vacancies/999999/duplicates")).status_code == 404


async def test_feed_compare_with(client, db: async_sessionmaker[AsyncSession]) -> None:
    """«ещё в N» leads to the comparison: an unconfirmed member first (spec 001 §8.1, 004 §3.3)."""
    a = await vid(client, "Senior Python Developer", "hh")
    b = await vid(client, "Senior Python Developer", "tg")
    c = await vid(client, "Старый Python стажёр", "tg")

    async def pairs(**params) -> dict[int, int | None]:
        items = (await client.get("/api/vacancies", params=params)).json()["items"]
        return {i["id"]: i["compare_with"] for i in items}

    assert (await pairs())[a] is None
    await client.post(f"/api/vacancies/{a}/links", json={"other_id": b})
    await client.post(f"/api/vacancies/{a}/links", json={"other_id": c})
    assert (await pairs())[a] == b  # the first other member
    async with db.begin() as s:
        await s.execute(update(Vacancy).where(Vacancy.id == c).values(link_pending=True))
    assert (await pairs())[a] == c  # the unconfirmed one
    tg = await pairs(source_id="tg")
    assert tg[c] == a and tg[b] == c  # the unconfirmed one compares with the canonical


async def test_delete_exclusions_bulk(client) -> None:
    v = await vid(client, "Java разработчик", "hh")
    assert (await client.delete(f"/api/vacancies/{v}")).status_code == 204
    excl = (await client.get("/api/exclusions")).json()
    assert excl["total"] == 1 and excl["items"][0]["title"] == "Java разработчик"
    assert excl["items"][0]["company"] == "Globex"

    old = {"filters": {"published_to": (T0 - timedelta(days=15)).isoformat()}}
    count = {"count": 1, "applications": 0}
    assert (
        await client.post("/api/vacancies/delete", json={**old, "dry_run": True})
    ).json() == count
    assert len(await ids(client)) == 3
    assert (
        await client.post("/api/vacancies/delete", json={**old, "dry_run": False})
    ).json() == count
    assert len(await ids(client)) == 2

    excl = (await client.get("/api/exclusions", params={"q": "java"})).json()
    r = await client.post("/api/exclusions/delete", json={"ids": [excl["items"][0]["id"]]})
    assert r.json()["count"] == 1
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


async def test_reorder_sources(client) -> None:
    r = await client.put("/api/sources/order", json={"ids": ["tg", "hh"]})
    assert r.status_code == 204, r.text
    assert [x["id"] for x in (await client.get("/api/sources")).json()] == ["tg", "hh"]
    assert "# comment kept" in client.store.raw()
    assert (await client.put("/api/sources/order", json={"ids": ["tg", "tg"]})).status_code == 422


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
            "source_id": "manual",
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

    # Hidden vacancies are not counted, but the source stays listed.
    await client.patch(f"/api/vacancies/{v['id']}", json={"hidden": True})
    sources = {s["id"]: s for s in (await client.get("/api/sources")).json()}
    assert (sources["manual"]["total"], sources["manual"]["new_count"]) == (0, 0)

    bad = await client.post(
        "/api/vacancies", json={"source_id": "manual", "title": "x", "metadata": {"skills": ["Go"]}}
    )
    assert bad.status_code == 422
    assert (
        await client.post("/api/vacancies", json={"source_id": "manual", "title": " "})
    ).status_code == 422

    assert (await client.delete(f"/api/vacancies/{v['id']}")).status_code == 204
    assert (await client.get("/api/exclusions")).json()["total"] == 0  # never collected again


def test_manual_source_id_is_reserved() -> None:
    from vacancy_aggregator.config import ConfigError, parse_config

    with pytest.raises(ConfigError, match="reserved"):
        parse_config("keywords: [x]\nsources: [{id: manual, platform: rvc}]", Path("s.yaml"))


async def apply(client, vacancy_id: int, name: str = "cv.pdf", content: bytes = b"%PDF-1.4 cv"):
    return await client.post(
        f"/api/vacancies/{vacancy_id}/application",
        files={"resume": (name, content, "application/pdf")},
        data={"cover_letter": "Здравствуйте!"},
    )


async def test_application_rules_and_timeline(client) -> None:
    v = await vid(client, "Senior Python Developer", "hh")
    base = f"/api/vacancies/{v}/application"
    # Nothing can change before applying (spec 002 §3 p.2-3).
    no_app = await client.post(f"{base}/stage", json={"stage": "screening", "comment": "x"})
    assert no_app.status_code == 409
    assert (
        await client.post(f"{base}/outcome", json={"outcome": "offer", "comment": "x"})
    ).status_code == 409

    assert (await apply(client, v, name="cv.exe")).status_code == 422
    assert (await apply(client, v, content=b"")).status_code == 422
    r = await apply(client, v)
    assert r.status_code == 201, r.text
    app = r.json()
    assert (app["stage"], app["outcome"], app["cover_letter"]) == ("applied", None, "Здравствуйте!")
    assert app["resume"]["name"] == "cv.pdf" and app["can_cancel"]
    assert (await apply(client, v)).status_code == 409  # one application per vacancy

    resume = await client.get(f"{base}/resume")
    assert resume.content == b"%PDF-1.4 cv" and "cv.pdf" in resume.headers["content-disposition"]

    assert (
        await client.post(f"{base}/stage", json={"stage": "screening", "comment": " "})
    ).status_code == 422
    r = await client.post(f"{base}/stage", json={"stage": "technical", "comment": "позвали"})
    assert r.json()["stage"] == "technical" and not r.json()["can_cancel"]
    back = await client.post(f"{base}/stage", json={"stage": "screening", "comment": "ещё созвон"})
    assert back.json()["stage"] == "screening"  # any direction (spec 002 §3 p.10)
    assert (
        await client.post(f"{base}/outcome", json={"outcome": "offer", "comment": ""})
    ).status_code == 422
    await client.post(f"{base}/outcome", json={"outcome": "offer", "comment": "ура"})
    r = await client.post(f"{base}/outcome", json={"outcome": None, "comment": "отозвали"})
    events = [(e["kind"], e["from_value"], e["to_value"], e["comment"]) for e in r.json()["events"]]
    assert events == [
        ("applied", None, "applied", ""),
        ("stage", "applied", "technical", "позвали"),
        ("stage", "technical", "screening", "ещё созвон"),
        ("outcome", None, "offer", "ура"),
        ("outcome", "offer", None, "отозвали"),
    ]
    assert (await client.delete(base)).status_code == 409  # not cancellable any more

    detail = (await client.get(f"/api/vacancies/{v}")).json()
    assert detail["application"]["stage"] == "screening" and detail["stage"] == "screening"
    board = (await client.get("/api/applications")).json()
    assert [b["vacancy"]["id"] for b in board] == [v]


async def test_cancel_and_delete_remove_the_resume(client) -> None:
    a = await vid(client, "Senior Python Developer", "hh")
    b = await vid(client, "Java разработчик", "hh")
    await apply(client, a)
    await apply(client, b)
    assert len(list(client.uploads.iterdir())) == 1  # the same content: one library file
    assert (await client.delete(f"/api/vacancies/{a}/application")).status_code == 204
    assert (await client.get(f"/api/vacancies/{a}/application")).status_code == 404
    count = await client.post(
        "/api/vacancies/delete", json={"filters": {"q": "java"}, "dry_run": True}
    )
    assert count.json() == {"count": 1, "applications": 1}
    assert (await client.delete(f"/api/vacancies/{b}")).status_code == 204
    assert list(client.uploads.iterdir()) == []


async def test_priority_notes_and_feed_filters(client) -> None:
    py = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    assert (await client.patch(f"/api/vacancies/{py}", json={"priority": 6})).status_code == 422
    await client.patch(f"/api/vacancies/{py}", json={"priority": 1, "notes": "созвон в пн"})
    await client.patch(f"/api/vacancies/{java}", json={"priority": 5})
    await client.patch(f"/api/vacancies/{tg}", json={"priority": 3, "hidden": False})
    r = (await client.patch(f"/api/vacancies/{tg}", json={"hidden": False})).json()
    assert r["priority"] == 3  # not sent -> unchanged

    by_priority = await ids(client, sort="priority")
    assert by_priority == [
        "Java разработчик@hh",
        "Senior Python Developer@tg",
        "Senior Python Developer@hh",
        "Старый Python стажёр@tg",
    ]
    page = (await client.get("/api/vacancies", params={"sort": "priority", "limit": 2})).json()
    rest = await client.get(
        "/api/vacancies", params={"sort": "priority", "limit": 2, "cursor": page["next_cursor"]}
    )
    assert [i["priority"] for i in page["items"] + rest.json()["items"]] == [5, 3, 1, None]
    # Ascending: lowest first, without a priority still last (spec 001 §8.1).
    page = (
        await client.get("/api/vacancies", params={"sort": "priority", "order": "asc", "limit": 2})
    ).json()
    rest = await client.get(
        "/api/vacancies",
        params={"sort": "priority", "order": "asc", "limit": 2, "cursor": page["next_cursor"]},
    )
    assert [i["priority"] for i in page["items"] + rest.json()["items"]] == [1, 3, 5, None]

    assert await ids(client, priority=[1, 3]) == [
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
    ]
    await apply(client, java)
    await client.post(
        f"/api/vacancies/{java}/application/stage", json={"stage": "final", "comment": "!"}
    )
    assert await ids(client, has_application="true") == ["Java разработчик@hh"]
    assert await ids(client, stage="final") == ["Java разработчик@hh"]
    assert await ids(client, outcome="none") == ["Java разработчик@hh"]
    assert await ids(client, outcome="offer") == []
    # Without an outcome yet: `show_outcome=false` keeps it (spec 001 §8.2).
    everything = await ids(client)
    assert await ids(client, show_outcome="false") == everything
    await client.post(
        f"/api/vacancies/{java}/application/outcome", json={"outcome": "offer", "comment": "ура"}
    )
    # Hidden with its outcome; positions without an application stay.
    without = [i for i in everything if i != "Java разработчик@hh"]
    assert await ids(client, show_outcome="false") == without
    assert await ids(client) == everything  # the API shows all by default
    await client.post(
        f"/api/vacancies/{java}/application/outcome", json={"outcome": None, "comment": "нет"}
    )
    item = (await client.get("/api/vacancies", params={"source_id": "hh"})).json()["items"]
    notes = {i["title"]: (i["notes"], i["stage"]) for i in item}
    assert notes == {
        "Senior Python Developer": ("созвон в пн", None),
        "Java разработчик": ("", "final"),
    }

    await client.patch(f"/api/vacancies/{py}", json={"priority": None})
    assert (await client.get(f"/api/vacancies/{py}")).json()["priority"] is None


async def test_catalog(client) -> None:
    catalog = (await client.get("/api/applications/catalog")).json()
    assert [p["value"] for p in catalog["priorities"]] == [5, 3, 1]
    assert catalog["priorities"][0]["label"] == "высокий"
    assert catalog["stages"][0] == {"value": "applied", "label": "откликнулся"}


async def test_application_in_another_group_member(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    await client.post(f"/api/vacancies/{hh}/links", json={"other_id": tg})
    await apply(client, tg)
    # The group's application is seen and changed from any member (spec 002 §3 p.8).
    common = (await client.get("/api/vacancies")).json()["items"]
    card = next(i for i in common if i["id"] == hh)  # the canonical card of the group
    assert card["stage"] == "applied" and card["other_application"]
    own = (await client.get("/api/vacancies", params={"source_id": "tg"})).json()["items"]
    mine = next(i for i in own if i["id"] == tg)
    assert mine["stage"] == "applied" and not mine["other_application"]
    assert (await apply(client, hh)).status_code == 409
    r = await client.post(
        f"/api/vacancies/{hh}/application/stage", json={"stage": "screening", "comment": "!"}
    )
    assert r.json()["stage"] == "screening" and r.json()["vacancy_id"] == tg
    assert (await client.get(f"/api/vacancies/{hh}/application/resume")).status_code == 200
    assert set(await ids(client, has_application="true", dedup="false")) == {
        "Senior Python Developer@hh",
        "Senior Python Developer@tg",
    }
    assert await ids(client, stage="screening") == ["Senior Python Developer@hh"]


async def test_group_shares_priority_notes_hidden(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    java = await vid(client, "Java разработчик", "hh")
    await client.patch(f"/api/vacancies/{hh}", json={"priority": 1, "notes": "hh: созвон"})
    await client.patch(f"/api/vacancies/{tg}", json={"priority": 3, "notes": "tg: через @hr"})
    await client.patch(f"/api/vacancies/{java}", json={"hidden": True})

    # Linking merges: max priority, hidden if any, notes of the current one first.
    d = (await client.post(f"/api/vacancies/{tg}/links", json={"other_id": hh})).json()
    assert (d["priority"], d["notes"]) == (3, "tg: через @hr\n\n---\n\nhh: созвон")
    other = (await client.get(f"/api/vacancies/{hh}")).json()
    assert (other["priority"], other["notes"]) == (3, d["notes"])
    d = (await client.post(f"/api/vacancies/{hh}/links", json={"other_id": java})).json()
    assert d["hidden"] and d["group_size"] == 3  # a new duplicate of a hidden one disappears
    for v in (hh, tg, java):
        assert (await client.get(f"/api/vacancies/{v}")).json()["hidden"]

    # A change on any member applies to the whole group.
    await client.patch(f"/api/vacancies/{java}", json={"hidden": False, "priority": 5})
    await client.patch(f"/api/vacancies/{hh}", json={"notes": "общие"})
    for v in (hh, tg, java):
        d = (await client.get(f"/api/vacancies/{v}")).json()
        assert (d["hidden"], d["priority"], d["notes"]) == (False, 5, "общие")

    # Unlinked: keeps the values, then lives on its own.
    await client.delete(f"/api/vacancies/{java}/group")
    await client.patch(f"/api/vacancies/{java}", json={"priority": 1})
    assert (await client.get(f"/api/vacancies/{java}")).json()["notes"] == "общие"
    assert (await client.get(f"/api/vacancies/{hh}")).json()["priority"] == 5


def test_merge_notes() -> None:
    from vacancy_aggregator.domain.groups import merge_notes

    assert merge_notes("a", "") == "a"
    assert merge_notes("  ", "b") == "b"
    assert merge_notes("a\n", " a ") == "a\n"
    assert merge_notes("a\n", "b") == "a\n\n---\n\nb"


async def test_link_with_two_applications_and_delete_hands_over(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    java = await vid(client, "Java разработчик", "hh")
    await apply(client, hh)
    await apply(client, java)
    r = await client.post(f"/api/vacancies/{java}/links", json={"other_id": hh})
    assert r.status_code == 409 and "отклик" in r.json()["detail"]
    assert (await client.get(f"/api/vacancies/{java}")).json()["group_size"] == 1

    await client.post(f"/api/vacancies/{tg}/links", json={"other_id": hh})  # tg is canonical
    count = await client.post(
        "/api/vacancies/delete", json={"filters": {"source_id": "hh"}, "dry_run": True}
    )
    assert count.json() == {"count": 2, "applications": 1}  # only java's is lost
    assert (await client.delete(f"/api/vacancies/{hh}")).status_code == 204
    app = (await client.get(f"/api/vacancies/{tg}/application")).json()
    assert app["vacancy_id"] == tg and app["stage"] == "applied"
    assert len(list(client.uploads.iterdir())) == 1  # the shared library file is still there


async def test_bulk_delete_whole_groups(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    await vid(client, "Java разработчик", "hh")
    await client.post(f"/api/vacancies/{tg}/links", json={"other_id": hh})  # tg is canonical
    body = {"filters": {"q": "senior"}, "dry_run": True}
    count = await client.post("/api/vacancies/delete", json=body)
    assert count.json()["count"] == 1  # the group's card only
    whole = body | {"whole_groups": True}
    assert (await client.post("/api/vacancies/delete", json=whole)).json()["count"] == 2
    # A source feed is not deduplicated: the flag changes nothing there.
    in_source = {"filters": {"source_id": "hh", "q": "senior"}, "whole_groups": True}
    assert (await client.post("/api/vacancies/delete", json=in_source)).json()["count"] == 1
    r = await client.post("/api/vacancies/delete", json=whole | {"dry_run": False})
    assert r.json()["count"] == 2
    assert (await client.get(f"/api/vacancies/{hh}")).status_code == 404


async def test_bulk_hide(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    java = await vid(client, "Java разработчик", "hh")
    await client.post(f"/api/vacancies/{tg}/links", json={"other_id": hh})
    body = {"filters": {"source_id": "hh", "q": "senior"}, "dry_run": True}
    assert (await client.post("/api/vacancies/hide", json=body)).json()["count"] == 1
    r = await client.post("/api/vacancies/hide", json=body | {"dry_run": False})
    assert r.json()["count"] == 1
    # The whole position is hidden: in the other source's feed too (spec §8.3).
    for v in (hh, tg):
        detail = (await client.get(f"/api/vacancies/{v}")).json()
        assert detail["hidden"] is True
    assert (await client.get(f"/api/vacancies/{java}")).json()["hidden"] is False
    # Hidden ones are not counted again, even when shown.
    shown = {"filters": {"q": "senior", "show_hidden": True}, "dry_run": True}
    assert (await client.post("/api/vacancies/hide", json=shown)).json()["count"] == 0
    bad = {"filters": {"q": "(senior"}, "dry_run": True}
    assert (await client.post("/api/vacancies/hide", json=bad)).status_code == 422


async def test_hide_reasons_and_visibility(client) -> None:
    """Spec 029 §3.2, §6: reasons on hiding, the visibility, notes and reasons filters."""
    hh = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    r = await client.patch(
        f"/api/vacancies/{hh}", json={"hidden": True, "hide_reasons": ["salary", "company"]}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["hidden"], r.json()["hide_reasons"]) == (True, ["salary", "company"])
    bad = await client.patch(f"/api/vacancies/{hh}", json={"hide_reasons": ["mood"]})
    assert bad.status_code == 422
    await client.patch(f"/api/vacancies/{java}", json={"notes": "  "})
    visible = await ids(client, source_id="hh")
    assert visible == ["Java разработчик@hh"]
    assert await ids(client, source_id="hh", visibility="hidden") == ["Senior Python Developer@hh"]
    assert len(await ids(client, source_id="hh", visibility="all")) == 2
    # Old links and saved filters: `show_hidden=true` is «all».
    assert len(await ids(client, source_id="hh", show_hidden="true")) == 2
    everything = {"source_id": "hh", "visibility": "all"}
    assert await ids(client, **everything, hide_reasons="salary") == ["Senior Python Developer@hh"]
    assert await ids(client, **everything, notes="has") == []  # spaces are no notes
    assert len(await ids(client, **everything, notes="none")) == 2
    await client.patch(f"/api/vacancies/{hh}", json={"notes": "6+ лет"})
    assert await ids(client, **everything, notes="has") == ["Senior Python Developer@hh"]
    assert await ids(client, **everything, returned="true") == []


async def test_keep_drops_the_returned_mark(client, db) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    async with db.begin() as s:
        group_id = (await s.get_one(Vacancy, hh)).group_id
        await s.execute(
            update(VacancyGroup)
            .where(VacancyGroup.id == group_id)
            .values(returned_at=datetime.now(UTC), returned_changes=[])
        )
    assert await ids(client, source_id="hh", returned="true") == ["Senior Python Developer@hh"]
    r = await client.post(f"/api/vacancies/{hh}/keep")
    assert r.status_code == 200 and r.json()["returned_at"] is None
    assert await ids(client, source_id="hh", returned="true") == []


async def test_bulk_hide_sets_reasons(client) -> None:
    java = await vid(client, "Java разработчик", "hh")
    body = {"filters": {"source_id": "hh", "q": "java"}, "dry_run": False}
    r = await client.post("/api/vacancies/hide", json=body | {"hide_reasons": ["stack"]})
    assert r.json()["count"] == 1
    detail = (await client.get(f"/api/vacancies/{java}")).json()
    assert (detail["hidden"], detail["hide_reasons"]) == (True, ["stack"])


async def test_board_candidates(client) -> None:
    py = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    old = await vid(client, "Старый Python стажёр", "tg")
    for vacancy_id, priority in ((py, 3), (java, 5), (tg, 3), (old, 1)):
        await client.patch(f"/api/vacancies/{vacancy_id}", json={"priority": priority})
    await apply(client, java)  # with an application: in the stage columns, not here

    items = (await client.get("/api/applications/candidates")).json()
    # by priority, newest first within a level (hh is newer than tg in the fixture)
    assert [(i["id"], i["priority"]) for i in items] == [(py, 3), (tg, 3), (old, 1)]

    # A group once (its canonical); out of the column if any member has an application.
    await client.post(f"/api/vacancies/{tg}/links", json={"other_id": py})
    items = (await client.get("/api/applications/candidates")).json()
    assert [i["id"] for i in items] == [tg, old]
    by_source = await client.get("/api/applications/candidates", params={"source_id": "hh"})
    assert [i["id"] for i in by_source.json()] == [py]
    await apply(client, py)
    assert [i["id"] for i in (await client.get("/api/applications/candidates")).json()] == [old]
    filtered = await client.get(
        "/api/applications/candidates", params={"source_id": "tg", "q": "стаж"}
    )
    assert [i["id"] for i in filtered.json()] == [old]


async def test_refresh_endpoint_and_delete_without_excluding(client) -> None:
    v = await vid(client, "Senior Python Developer", "hh")
    r = await client.post(f"/api/vacancies/{v}/refresh")
    assert r.status_code == 202 and r.json()["vacancy_id"] == v and r.json()["status"] == "queued"
    assert (await client.get(f"/api/runs/{r.json()['id']}")).json()["trigger"] == "refresh"
    sources = {s["id"]: s for s in (await client.get("/api/sources")).json()}
    assert not sources["hh"]["running"] and sources["hh"]["last_run"] is None  # not a source run

    manual = (
        await client.post("/api/vacancies", json={"source_id": "manual", "title": "Mine"})
    ).json()
    assert (await client.post(f"/api/vacancies/{manual['id']}/refresh")).status_code == 409

    java = await vid(client, "Java разработчик", "hh")
    assert (
        await client.delete(f"/api/vacancies/{java}", params={"exclude": "false"})
    ).status_code == 204
    assert (await client.get("/api/exclusions")).json()["total"] == 0
    bulk = {"filters": {"q": "стажёр"}, "dry_run": False, "exclude": False}
    assert (await client.post("/api/vacancies/delete", json=bulk)).json()["count"] == 1
    assert (await client.get("/api/exclusions")).json()["total"] == 0


async def test_auto_link_confirm_reject_and_pending_filter(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    body = {
        "source_id": "manual",
        "title": "Senior Python Developer",
        "description_text": "Django, PostgreSQL, удалённо",
    }
    new = (await client.post("/api/vacancies", json=body)).json()  # a manual duplicate
    assert new["link_pending"] and new["group_pending"] and new["link_score"] >= 0.7
    assert new["group_size"] == 2
    member = next(m for m in new["group"] if m["id"] == new["id"])
    assert member["link_pending"]
    assert await ids(client, linked="pending") == ["Senior Python Developer@hh"]  # canonical
    await client.patch(f"/api/vacancies/{hh}", json={"hidden": True})  # hides the group
    assert await ids(client, linked="pending") == ["Senior Python Developer@hh"]  # still listed
    assert "Senior Python Developer@hh" not in await ids(client)
    await client.patch(f"/api/vacancies/{hh}", json={"hidden": False})
    status = (await client.get("/api/dedup/status")).json()
    assert status["pending_groups"] == 1 and status["total"] == 5
    for source_id, n in (("hh", 1), ("manual", 1), ("tg", 0)):  # only groups with its vacancies
        r = await client.get("/api/dedup/status", params={"source_id": source_id})
        assert r.json()["pending_groups"] == n

    # The comparison previews the confirmation: the new side's values take part (006 §4).
    await client.patch(f"/api/vacancies/{new['id']}/metadata", json={"set": {"company": "Globex"}})
    cmp = (await client.get("/api/compare", params={"ids": [hh, new["id"]]})).json()
    assert cmp["same_position"]
    company = {f["key"]: f for f in cmp["fields"]}["company"]
    assert (company["status"], company["value"]) == ("by_trust", "Globex")  # not "same"
    assert (await client.get(f"/api/vacancies/{hh}")).json()["group_conflicts"] == 0

    d = (await client.post(f"/api/vacancies/{new['id']}/link/confirm")).json()
    assert not d["link_pending"] and not d["group_pending"]
    assert await ids(client, linked="pending") == []

    other = (await client.post("/api/vacancies", json=body | {"title": "Senior Python Dev"})).json()
    assert other["link_pending"]
    d = (await client.post(f"/api/vacancies/{other['id']}/link/reject")).json()
    assert d["group_size"] == 1 and not d["link_pending"]
    preview = await client.get("/api/dedup/preview", params={"threshold": 0.7})
    # The tg duplicate (not in a group, a stored pair with the new one) waits for a pass.
    assert preview.json() == {"vacancies": 1}

    await client.post(f"/api/vacancies/{hh}/links", json={"other_id": other["id"]})
    group = (await client.get(f"/api/vacancies/{hh}")).json()["group_id"]
    assert (await client.post(f"/api/groups/{group}/confirm")).status_code == 204


# --- spec 006: positions ------------------------------------------------------------------


async def test_position_merges_metadata_and_feed_filters_by_it(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    await client.patch(f"/api/vacancies/{tg}/metadata", json={"set": {"seniority": "middle"}})
    assert await ids(client, source_id="tg", has_contacts="true", seniority="senior") == []

    r = await client.get("/api/compare", params={"ids": [hh, tg]})
    assert r.status_code == 200, r.text
    preview = r.json()
    assert not preview["same_position"]
    fields = {f["key"]: f for f in preview["fields"]}
    assert fields["contacts"]["status"] == "filled"
    assert fields["salary"]["value"] == {"salary_from": 3000, "salary_currency": "USD"}
    assert fields["seniority"]["status"] == "by_trust"  # manual beats platform
    assert fields["seniority"]["value"] == "middle"

    r = await client.post(f"/api/vacancies/{hh}/links", json={"other_id": tg})
    assert r.status_code == 200, r.text
    # The tg vacancy is found by the position's values (spec 006 §3.4).
    acme = await company(client, "Acme")
    assert await ids(client, source_id="tg", company=acme) == ["Senior Python Developer@tg"]
    assert await ids(client, source_id="hh", has_contacts="true") == ["Senior Python Developer@hh"]
    item = (await client.get("/api/vacancies", params={"source_id": "tg"})).json()["items"][0]
    assert item["metadata"]["company"] == "Acme" and item["group_size"] == 2
    d = (await client.get(f"/api/vacancies/{tg}")).json()
    assert "company" not in d["metadata"]  # the card shows the vacancy's own values …
    assert d["position_metadata"]["company"] == "Acme"  # … and the position's next to them


async def test_conflicts_resolved_by_side_and_value(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    java = await vid(client, "Java разработчик", "hh")
    await client.post(f"/api/vacancies/{hh}/links", json={"other_id": java})
    cmp = (await client.get("/api/compare", params={"ids": [hh, java]})).json()
    group = cmp["group_id"]
    fields = {f["key"]: f for f in cmp["fields"]}
    assert fields["company"]["status"] == "conflict"
    assert fields["work_format"]["value"] == ["remote", "office"]  # lists are united
    assert cmp["preview"]["conflicts"] == 2  # company, experience_min
    assert (await client.get(f"/api/vacancies/{hh}")).json()["group_conflicts"] == 2

    r = await client.post(f"/api/groups/{group}/resolutions", json={"from": java})
    assert r.status_code == 204, r.text
    globex = await company(client, "Globex")
    assert await ids(client, company=globex) == ["Senior Python Developer@hh"]  # canonical
    assert (await client.get(f"/api/vacancies/{hh}")).json()["group_conflicts"] == 0
    # A pointer follows the vacancy's value; a value is frozen.
    await client.patch(f"/api/vacancies/{java}/metadata", json={"set": {"company": "Initech"}})
    initech = await company(client, "Initech")
    assert await ids(client, company=initech) == ["Senior Python Developer@hh"]
    r = await client.put(f"/api/groups/{group}/resolutions/company", json={"value": "Umbrella"})
    assert r.status_code == 204, r.text
    r = await client.put(
        f"/api/groups/{group}/resolutions/salary", json={"value": {"salary_to": 1}}
    )
    assert r.status_code == 204, r.text
    bad = await client.put(f"/api/groups/{group}/resolutions/seniority", json={"value": "boss"})
    assert bad.status_code == 422
    position = (await client.get(f"/api/vacancies/{hh}")).json()["position_metadata"]
    assert position["company"] == "Umbrella" and position["salary_to"] == 1
    assert "salary_from" not in position

    # Unlinking with «Сохранить значения позиции»: resolved values become overrides.
    d = (await client.delete(f"/api/vacancies/{java}/group", params={"keep_values": True})).json()
    assert d["group_size"] == 1
    assert d["manual_metadata"]["company"] == "Umbrella"
    assert d["manual_metadata"]["salary_to"] == 1 and d["manual_metadata"]["salary_from"] is None
    assert "experience_min" not in d["manual_metadata"]  # the pointer was to java: same value
    d = (await client.get(f"/api/vacancies/{hh}")).json()
    assert d["position_metadata"]["company"] == "Acme"  # alone: its own values again
    assert "company" not in d["manual_metadata"]


async def test_shared_data_lives_on_the_position(client) -> None:
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Senior Python Developer", "tg")
    await client.patch(f"/api/vacancies/{tg}", json={"priority": 4, "notes": "tg"})
    await client.post(f"/api/vacancies/{hh}/links", json={"other_id": tg})
    await client.patch(f"/api/vacancies/{hh}", json={"hidden": True})
    d = (await client.get(f"/api/vacancies/{tg}")).json()
    assert (d["priority"], d["notes"], d["hidden"]) == (4, "tg", True)
    assert "Senior Python Developer@tg" not in await ids(client, source_id="tg")
    d = (await client.delete(f"/api/vacancies/{tg}/group")).json()
    assert (d["priority"], d["notes"], d["hidden"]) == (4, "tg", True)  # a copy
    await client.patch(f"/api/vacancies/{tg}", json={"hidden": False})
    assert (await client.get(f"/api/vacancies/{hh}")).json()["hidden"] is True


async def test_notification_preview_and_test(client) -> None:
    # Without a run the preview uses the built-in data (spec 039 §8, 041 §5).
    r = await client.post(
        "/api/notifications/preview",
        json={
            "template": "{{ totals.new }}:{{ new_sets[0].name }}",
            "kind": "run",
            "sample": "full",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "11:Python", "error": None}

    r = await client.post(
        "/api/notifications/preview",
        json={
            "template": "{{ totals.new }}:{{ warnings|length }}",
            "kind": "run",
            "sample": "empty",
        },
    )
    assert r.status_code == 200 and r.json()["text"] == "0:0"

    r = await client.post(
        "/api/notifications/preview",
        json={
            "template": "{{ warnings|length }}:{{ errors|length }}",
            "kind": "digest",
            "sample": "failures",
        },
    )
    assert r.status_code == 200 and r.json()["text"] == "2:2"

    r = await client.post(
        "/api/notifications/preview",
        json={"template": "x", "kind": "run", "sample": "no-such-sample"},
    )
    assert r.status_code == 422

    r = await client.post(
        "/api/notifications/preview", json={"template": "{{ no_such }}", "kind": "digest"}
    )
    assert r.status_code == 200
    assert "no_such" in r.json()["error"]

    # An empty render is not sent at all; no token or chat is needed to answer that.
    r = await client.post("/api/notifications/test", json={"template": "", "kind": "run"})
    assert r.status_code == 200 and r.json()["empty"] is True

    r = await client.get("/api/notifications/default-template")
    assert r.status_code == 200 and "{{ v.line }}" in r.json()["template"]

    r = await client.get("/api/runs/999999/vacancies")
    assert r.status_code == 404


async def _merged_group(client: httpx.AsyncClient, db) -> int:
    """Link the newest hh vacancy with the oldest tg one: their position spans both sources."""
    hh = await vid(client, "Senior Python Developer", "hh")
    tg = await vid(client, "Старый Python стажёр", "tg")
    async with db.begin() as s:
        await groups.link(s, hh, tg)
    return hh


async def test_publication_refs_of_the_position(client, db) -> None:
    """Spec 048 §4.1: the item carries the position's first and last publication, with sources."""
    hh = await _merged_group(client, db)
    item = (await client.get(f"/api/vacancies/{hh}")).json()
    assert item["first_publication"]["source_id"] == "tg"
    assert datetime.fromisoformat(item["first_publication"]["at"]) == T0 - timedelta(days=30)
    assert item["last_publication"]["source_id"] == "hh"
    assert datetime.fromisoformat(item["last_publication"]["at"]) == T0
    # The vacancy's own date stays its own (comparison, history, notifications).
    assert datetime.fromisoformat(item["published_at"]) == T0


async def test_sort_by_first_and_last_publication(client, db) -> None:
    """Spec 048 §4.2: `published` sorts by the first date, `last_published` by the last."""
    await _merged_group(client, db)
    assert (await ids(client, sort="published", order="asc", limit=100))[0] == (
        "Senior Python Developer@hh"
    )
    lasts = await ids(client, sort="last_published", order="asc", limit=100)
    assert lasts[-1] == "Senior Python Developer@hh"
    page = (
        await client.get(
            "/api/vacancies", params={"sort": "last_published", "order": "asc", "limit": 2}
        )
    ).json()
    rest = (
        await client.get(
            "/api/vacancies",
            params={
                "sort": "last_published",
                "order": "asc",
                "limit": 2,
                "cursor": page["next_cursor"],
            },
        )
    ).json()
    assert page["next_cursor"]
    assert [i["title"] + "@" + i["source_id"] for i in page["items"] + rest["items"]] == lasts


async def test_publication_filters(client, db) -> None:
    """Spec 048 §4.3: `published_*` filters the first date, `last_published_*` — the last."""
    await _merged_group(client, db)
    since = (T0 - timedelta(days=25)).isoformat()
    assert "Senior Python Developer@hh" not in await ids(client, published_from=since, limit=100)
    assert "Senior Python Developer@hh" in await ids(client, last_published_from=since, limit=100)

    async with db.begin() as s:
        v = Vacancy(source_id="tg", external_id="no-date", title="Без даты")
        position_sync.new_vacancy(s, v)
        await position_sync.apply(s)
    assert await ids(client, missing=["published_at"]) == ["Без даты@tg"]
    assert await ids(client, missing=["last_published_at"]) == ["Без даты@tg"]
    # Without a platform date the displayed dates fall back to when the vacancy was found.
    found = (await client.get("/api/vacancies", params={"missing": ["published_at"]})).json()
    (item,) = found["items"]
    assert item["first_publication"]["source_id"] == "tg"
    assert datetime.fromisoformat(item["first_publication"]["at"]) == datetime.fromisoformat(
        item["first_seen_at"]
    )
    assert item["last_publication"] == item["first_publication"]


async def test_custom_sources(client) -> None:
    sources = "/api/sources"
    custom = f"{sources}/manual"
    vacancies = "/api/vacancies"
    assert (await client.post(vacancies, json={"title": "No source"})).status_code == 422
    for name in (" ", "Telegram", "Другой источник"):
        assert (await client.post(custom, json={"name": name})).status_code == 422
    response = await client.post(custom, json={"name": " LinkedIn "})
    assert response.status_code == 201
    row = response.json()
    sid, platform = row["id"], row["platform"]
    path = f"{custom}/{sid}"
    assert (await client.post(custom, json={"name": "linkedin"})).status_code == 422
    assert sid not in {s["id"] for s in (await client.get(sources)).json()}
    all_sources = (await client.get(sources + "?include_empty_manual=true")).json()
    assert {s["id"] for s in all_sources if not s["has_connector"]} == {sid, "manual"}
    assert (await client.get("/api/platforms")).json()[platform] == "LinkedIn"
    assert (await client.post(f"{sources}/{sid}/runs")).status_code == 404
    vacancy = (await client.post(vacancies, json={"title": "Manual", "source_id": "tg"})).json()
    assert vacancy["creation_method"] == "manual"
    url = f"{vacancies}/{vacancy['id']}"
    assert (await client.post(url + "/refresh")).status_code == 409
    assert (await client.patch(url + "/source", json={"source_id": "missing"})).status_code == 422
    moved = (await client.patch(url + "/source", json={"source_id": sid})).json()
    assert moved["platform"] == platform and moved["id"] == vacancy["id"]
    assert moved["first_seen_at"] == vacancy["first_seen_at"]
    assert await ids(client, source_id=sid) == ["Manual@" + sid]
    await client.patch(url, json={"hidden": True})
    assert (await client.delete(path)).status_code == 409
    assert sid in {s["id"] for s in (await client.get(sources)).json()}
    await client.patch(url + "/source", json={"source_id": "tg"})
    assert (await client.delete(url)).is_success
    assert (await client.get("/api/exclusions")).json()["total"] == 0
    cv = {"platform": platform, "name": "CV", "link": ""}
    external = "/api/cv/external"
    publication = (await client.post(external, json=cv)).json()
    assert (await client.patch(path, json={"name": "Jobs"})).json()["platform"] == platform
    assert (await client.get("/api/platforms")).json()[platform] == "Jobs"
    assert (await client.delete(path)).status_code == 409
    await client.delete(f"{external}/{publication['id']}")
    assert (await client.delete(path)).status_code == 204
    assert (await client.post(external, json=cv)).status_code == 422
    assert (await client.delete(custom + "/manual")).status_code == 422
    collected = await vid(client, "Java разработчик", "hh")
    r = await client.patch(f"{vacancies}/{collected}/source", json={"source_id": "manual"})
    assert r.status_code == 422


async def test_move_manual_keeps_history(client) -> None:
    created = await client.post(
        "/api/vacancies", json={"title": "From newsletter", "source_id": "manual"}
    )
    card = created.json()
    path = f"/api/vacancies/{card['id']}"
    assert (await apply(client, card["id"])).status_code == 201
    await client.patch(path + "/metadata", json={"set": {"company": "Acme"}})
    before = (await client.get(path)).json()
    moved = await client.patch(path + "/source", json={"source_id": "hh"})
    assert moved.status_code == 200
    after = moved.json()
    for key in ("id", "group_id", "first_seen_at", "application", "manual_metadata"):
        assert after[key] == before[key]
    assert after["manual_metadata"]["company"] == "Acme"
    assert after["application"]["resume"]["name"] == "cv.pdf"
    assert after["first_publication"]["source_id"] == "hh"
    assert (await client.get(path + "/application/resume")).content == b"%PDF-1.4 cv"
    assert await ids(client, source_id="manual") == []
