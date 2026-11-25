"""Company registry over HTTP and where it applies (spec 021 §4, §5, §7, §9)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.api.app import create_app
from vacancy_aggregator.api.deps import get_resumes, get_session, get_store
from vacancy_aggregator.config.store import ConfigStore
from vacancy_aggregator.db.models import Application, ApplicationEvent, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.domain.sources import sync_sources

pytestmark = pytest.mark.db

SETTINGS = """\
keywords: [python]
sources:
  - {id: hh, platform: hh, name: hh.ru}
"""
T0 = datetime(2026, 10, 1, tzinfo=UTC)
COMPANIES = ["Водород", "Водород", "ЗАО Водород", "VADAROD", "Globex", None]


@pytest.fixture
async def ids(db: async_sessionmaker[AsyncSession], tmp_path: Path) -> list[int]:
    store = ConfigStore(tmp_path / "settings.yaml")
    (tmp_path / "settings.yaml").write_text(SETTINGS, encoding="utf-8")
    store = ConfigStore(tmp_path / "settings.yaml")
    out = []
    async with db.begin() as s:
        await sync_sources(s, store.settings)
        for i, company in enumerate(COMPANIES):
            v = Vacancy(
                source_id="hh",
                external_id=str(i),
                title=f"Python developer {i}",
                description_text=f"Вакансия {i}",
                published_at=T0,
                first_published_at=T0,
                last_published_at=T0,
                source_metadata={"company": company} if company else {},
            )
            position_sync.new_vacancy(s, v)
            await position_sync.apply(s)
            out.append(v.id)
    return out


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession], tmp_path: Path, ids: list[int]
) -> AsyncIterator[httpx.AsyncClient]:
    store = ConfigStore(tmp_path / "settings.yaml")

    async def session() -> AsyncIterator[AsyncSession]:
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        yield c


async def apply(db: async_sessionmaker[AsyncSession], vacancy_id: int, outcome: str | None) -> None:
    async with db.begin() as s:
        application = Application(
            vacancy_id=vacancy_id,
            stage="applied",
            outcome=outcome,
            resume_name="cv.pdf",
            resume_type="application/pdf",
            resume_size=1,
            resume_path="cv.pdf",
        )
        s.add(application)
        await s.flush()
        s.add(ApplicationEvent(application_id=application.id, kind="applied"))


async def by_name(client: httpx.AsyncClient) -> dict[str, dict]:
    r = await client.get("/companies")
    assert r.status_code == 200
    return {c["name"]: c for c in r.json()}


async def test_registry_and_merge(client: httpx.AsyncClient, ids: list[int]) -> None:
    companies = await by_name(client)
    water = companies["Водород"]
    assert {n["name"] for n in water["names"]} == {"Водород", "ЗАО Водород"}
    assert water["vacancies"] == 3
    vadarod = companies["VADAROD"]

    dups = (await client.get("/companies/duplicates")).json()
    assert [(d["a"]["name"], d["b"]["name"], d["reason"]) for d in dups] == [
        ("Водород", "VADAROD", "translit")
    ]

    # The filter and the facet by company (§9 p.2).
    feed = (await client.get("/vacancies", params={"company": water["id"], "dedup": False})).json()
    assert {i["id"] for i in feed["items"]} == set(ids[:3])
    r = await client.post(f"/companies/{water['id']}/merge", json={"from_id": vadarod["id"]})
    assert r.status_code == 200 and r.json()["vacancies"] == 4
    feed = (await client.get("/vacancies", params={"company": water["id"], "dedup": False})).json()
    assert {i["id"] for i in feed["items"]} == set(ids[:4])
    assert {i["company"] for i in feed["items"]} == {"Водород"}
    facets = (await client.get("/metadata/facets")).json()
    assert [water["id"], "Водород", 4] in facets["companies"]
    assert not [f for f in facets["companies"] if f[1] == "VADAROD"]
    assert ["Водород", 4] in facets["values"]["company"]

    # The company is not searched (001 §8.2, B73): the filter is for it.
    found = (await client.get("/vacancies", params={"q": "VADAROD", "dedup": False})).json()
    assert found["items"] == []

    r = await client.post(f"/companies/{water['id']}/merge", json={"from_id": water["id"]})
    assert r.status_code == 422


async def test_split_rename_distinct(client: httpx.AsyncClient) -> None:
    water = (await by_name(client))["Водород"]
    zao = next(n for n in water["names"] if n["name"] == "ЗАО Водород")
    r = await client.post(f"/companies/names/{zao['id']}/split")
    assert r.status_code == 200 and r.json()["name"] == "ЗАО Водород"
    assert r.json()["vacancies"] == 1

    r = await client.patch(f"/companies/{water['id']}", json={"name": "ЗАО Водород"})
    assert r.status_code == 409
    r = await client.patch(f"/companies/{water['id']}", json={"name": "Водород Group"})
    assert r.status_code == 200 and r.json()["name"] == "Водород Group"

    companies = await by_name(client)
    a, b = companies["Водород Group"]["id"], companies["VADAROD"]["id"]
    assert (
        await client.post("/companies/distinct", json={"a_id": b, "b_id": a})
    ).status_code == 204
    dups = (await client.get("/companies/duplicates")).json()
    assert not [d for d in dups if {d["a"]["id"], d["b"]["id"]} == {a, b}]


async def test_notes_and_applications(
    client: httpx.AsyncClient, db: async_sessionmaker[AsyncSession], ids: list[int]
) -> None:
    water = (await by_name(client))["Водород"]
    r = await client.patch(f"/companies/{water['id']}", json={"notes": "долгий найм"})
    assert r.status_code == 200
    await apply(db, ids[0], "rejected")

    card = (await client.get(f"/vacancies/{ids[2]}")).json()  # ЗАО Водород
    assert card["company"] == "Водород" and card["company_raw"] == "ЗАО Водород"
    assert card["company_notes"] == "долгий найм"
    assert card["company_names"] == ["Водород", "ЗАО Водород"]
    assert card["company_applications"] == 1
    assert card["company_last_application"]["outcome"] == "rejected"
    assert [a["vacancy_id"] for a in card["company_applications_list"]] == [ids[0]]

    own = (await client.get(f"/vacancies/{ids[0]}")).json()
    assert own["company_applications"] == 0  # its own application does not count

    feed = await client.get("/vacancies", params={"applied_to_company": True, "dedup": False})
    assert {i["id"] for i in feed.json()["items"]} == {ids[1], ids[2]}
    detail = (await client.get(f"/companies/{water['id']}")).json()
    assert detail["applications"] == 1 and detail["applications_list"][0]["vacancy_id"] == ids[0]


async def test_manual_value_kept_and_attached(
    client: httpx.AsyncClient, db: async_sessionmaker[AsyncSession], ids: list[int]
) -> None:
    r = await client.patch(
        f"/vacancies/{ids[4]}/metadata", json={"set": {"company": "ООО Водород"}}
    )
    assert r.status_code == 200
    assert r.json()["company"] == "Водород"
    water = (await by_name(client))["Водород"]
    vadarod = (await by_name(client))["VADAROD"]
    await client.post(f"/companies/{vadarod['id']}/merge", json={"from_id": water["id"]})
    async with db.begin() as s:
        manual = await s.scalar(select(Vacancy.manual_metadata).where(Vacancy.id == ids[4]))
    assert manual == {"company": "ООО Водород"}  # §9 p.4
    card = (await client.get(f"/vacancies/{ids[4]}")).json()
    assert card["company"] == "VADAROD"


async def test_board_search_by_company_name(
    client: httpx.AsyncClient, db: async_sessionmaker[AsyncSession], ids: list[int]
) -> None:
    await apply(db, ids[3], None)  # VADAROD
    water = (await by_name(client))["Водород"]
    vadarod = (await by_name(client))["VADAROD"]
    await client.post(f"/companies/{water['id']}/merge", json={"from_id": vadarod["id"]})
    board = (await client.get("/applications", params={"q": "зао вод"})).json()
    assert [b["vacancy"]["id"] for b in board] == [ids[3]]
    assert board[0]["vacancy"]["company"] == "Водород"
