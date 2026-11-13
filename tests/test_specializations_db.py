"""The specializations registry on stored vacancies and in the API (spec 013 §3, §5)."""

from pathlib import Path

import pytest
from sqlalchemy import select

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import position_sync, vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.skills import Registry
from vacancy_aggregator.specializations import SpecializationStore, parse_specializations

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    "keywords: [python]\nsources:\n  - {id: hh, platform: hh}\n", Path("settings.yaml")
).settings
SKILLS = Registry.empty()
OLD = parse_specializations({"specializations": [{"name": "Backend"}]})
NEW = parse_specializations(
    {"specializations": [{"name": "Backend", "fallback": ["python developer"]}]}
)


async def test_reextract_follows_the_registry(db, monkeypatch) -> None:
    current = OLD
    monkeypatch.setattr(vacancies, "current_registry", lambda: SKILLS)
    monkeypatch.setattr(vacancies, "current_specializations", lambda: current)
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        ids = []
        for i, title in enumerate(["Python Developer", "Senior Python Developer"]):
            item = NormalizedVacancy(external_id=str(i), title=title, description_text="")
            extracted = vacancies.extract_metadata(title, registry=SKILLS, specializations=OLD)
            ids.append((await vacancies.upsert_vacancy(s, "hh", item, extracted)).vacancy_id)
        manual = await s.get_one(Vacancy, ids[1])
        manual.manual_metadata = {"specialization": ["QA"]}
        position_sync.touch(s, manual)
        await position_sync.apply(s)

    async with db() as s:
        v = await s.get_one(Vacancy, ids[0])
        assert "specialization" not in v.source_metadata
        assert v.skills_version == vacancies.extraction_version(SKILLS, OLD)

    current = NEW
    assert await vacancies.reextract_stale(db, lambda: SKILLS, lambda: NEW) == (2, 2)
    async with db() as s:
        rows = {v.id: v for v in await s.scalars(select(Vacancy))}
        assert rows[ids[0]].source_metadata["specialization"] == ["Backend"]
        assert rows[ids[0]].metadata_origin["specialization"] == "extracted"
        assert rows[ids[1]].manual_metadata == {"specialization": ["QA"]}  # never touched
        assert rows[ids[1]].effective_metadata["specialization"] == ["QA"]
    assert await vacancies.reextract_stale(db, lambda: SKILLS, lambda: NEW) == (0, 0)


@pytest.fixture
async def client(db, tmp_path, monkeypatch):
    import httpx

    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_session,
        get_skill_store,
        get_specialization_store,
    )
    from vacancy_aggregator.skills import SkillStore

    path = tmp_path / "specializations.yaml"
    path.write_text(
        "specializations:\n  - name: QA  # testing\n    synonyms: [тестировщик]\n",
        encoding="utf-8",
    )
    store = SpecializationStore(path)
    skills = SkillStore(tmp_path / "skills.yaml")
    monkeypatch.setattr(vacancies, "current_registry", skills.load)
    monkeypatch.setattr(vacancies, "current_specializations", store.load)
    monkeypatch.setattr("vacancy_aggregator.extract.current_registry", skills.load)
    monkeypatch.setattr("vacancy_aggregator.extract.current_specializations", store.load)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: skills
    app.dependency_overrides[get_specialization_store] = lambda: store
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        for i, title in enumerate(["Тестировщик", "Python Developer", "python  developer"]):
            item = NormalizedVacancy(external_id=str(i), title=title, description_text="")
            await vacancies.upsert_vacancy(s, "hh", item, vacancies.extract_metadata(title))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def test_specializations_api(client, db) -> None:
    r = (await client.get("/api/specializations")).json()
    assert r["specializations"] == [
        {"name": "QA", "synonyms": ["тестировщик"], "fallback": [], "vacancies": 1}
    ]
    assert (r["stale"], r["total"], r["errors"]) == (0, 3, [])
    unmatched = (await client.get("/api/specializations/unmatched")).json()
    assert unmatched == [{"title": "Python Developer", "vacancies": 2}]
    fields = {f["name"]: f for f in (await client.get("/api/metadata/fields")).json()}
    assert fields["specialization"]["values"] == ["QA"]

    version = r["version"]
    body = {"name": "Backend", "fallback": ["python developer"]}
    r = await client.post("/api/specializations", json={"specialization": body, "version": version})
    assert r.status_code == 200, r.text
    assert r.json()["stale"] == 3
    assert "# testing" in client.store.path.read_text(encoding="utf-8")
    r = await client.post(
        "/api/specializations", json={"specialization": {"name": "X"}, "version": version}
    )
    assert r.status_code == 409
    r = await client.put(
        "/api/specializations/backend",
        json={"specialization": {"name": "Backend", "synonyms": ["Тестировщик"]}},
    )
    assert r.status_code == 422 and "уже занят" in str(r.json()["detail"]["errors"])
    r = await client.put("/api/specializations/nope", json={"specialization": {"name": "Nope"}})
    assert r.status_code == 404

    await vacancies.reextract_stale(db, Registry.empty, client.store.load)
    r = (await client.get("/api/specializations")).json()
    assert [(s["name"], s["vacancies"]) for s in r["specializations"]] == [
        ("QA", 1),
        ("Backend", 2),
    ]
    assert r["stale"] == 0
    assert (await client.get("/api/specializations/unmatched")).json() == []
    r = await client.delete("/api/specializations/Backend")
    assert [s["name"] for s in r.json()["specializations"]] == ["QA"]
