"""Skills registry on stored vacancies (spec 007 §3)."""

from pathlib import Path

import pytest
from sqlalchemy import select

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.skills.registry import parse_registry
from vacancy_aggregator.specializations import current_specializations

pytestmark = pytest.mark.db

SETTINGS = parse_config(
    "keywords: [python]\nsources:\n  - {id: hh, platform: hh}\n", Path("settings.yaml")
).settings
OLD = parse_registry(
    {
        "skills": [
            {"name": "PostgreSQL", "synonyms": ["postgres"]},
            {"name": "Kafka"},
            {"name": "Английский язык", "not_skill": True},
        ]
    }
)
NEW = parse_registry({"skills": [{"name": "PostgreSQL"}, {"name": "Kafka"}, {"name": "Redis"}]})


async def test_reextract_follows_the_registry(db, monkeypatch) -> None:
    current = OLD
    monkeypatch.setattr(vacancies, "current_registry", lambda: current)
    item = NormalizedVacancy(
        external_id="1",
        title="Python developer",
        description_text="Kafka, Redis",
        metadata={"skills": [{"name": "postgres"}, {"name": "Английский язык"}]},
    )
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        extracted = vacancies.extract_metadata("Kafka, Redis", registry=OLD)
        result = await vacancies.upsert_vacancy(s, "hh", item, extracted)
        await s.execute(  # a manual edit is never renamed
            Vacancy.__table__.update().values(manual_metadata={"skills": [{"name": "postgres"}]})
        )
    async with db() as s:
        v = await s.get_one(Vacancy, result.vacancy_id)
        assert v.platform_skills == ["postgres", "Английский язык"]
        assert v.source_metadata["skills"] == [
            {"name": "PostgreSQL"},
            {"name": "Kafka", "extracted": True},
        ]
        assert v.skills_version == vacancies.extraction_version(OLD, current_specializations())

    assert await vacancies.reextract_stale(db, lambda: OLD) == (0, 0)
    # "postgres" is no longer a synonym: the platform's name comes back; Redis is found now.
    assert await vacancies.reextract_stale(db, lambda: NEW) == (1, 1)
    async with db() as s:
        v = await s.scalar(select(Vacancy))
        assert v.source_metadata["skills"] == [
            {"name": "postgres"},
            {"name": "Английский язык"},
            {"name": "Kafka", "extracted": True},
            {"name": "Redis", "extracted": True},
        ]
        assert v.manual_metadata == {"skills": [{"name": "postgres"}]}
        assert v.skills_version == vacancies.extraction_version(NEW, current_specializations())
    assert await vacancies.reextract_stale(db, lambda: NEW) == (0, 0)


@pytest.fixture
async def client(db, tmp_path, monkeypatch):
    import httpx

    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_session, get_skill_store
    from vacancy_aggregator.skills import SkillStore

    path = tmp_path / "skills.yaml"
    path.write_text(
        "skills:\n  - name: PostgreSQL  # db\n    synonyms: [postgres]\n", encoding="utf-8"
    )
    store = SkillStore(path)
    monkeypatch.setattr(vacancies, "current_registry", store.load)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: store
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        for i, names in enumerate([["postgres", "Rust"], ["rust", "Go"], ["Go"]]):
            item = NormalizedVacancy(
                external_id=str(i),
                title="Python",
                metadata={"skills": [{"name": n} for n in names]},
            )
            await vacancies.upsert_vacancy(s, "hh", item, {})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.store = store  # type: ignore[attr-defined]
        yield c


async def test_skills_api(client, db) -> None:
    r = (await client.get("/api/skills")).json()
    assert r["skills"] == [
        {
            "name": "PostgreSQL",
            "synonyms": ["postgres"],
            "not_skill": False,
            "categories": [],
            "vacancies": 1,
        }
    ]
    assert r["categories"] == []
    assert (r["stale"], r["total"], r["errors"]) == (0, 3, [])
    unknown = (await client.get("/api/skills/unknown")).json()
    assert unknown == [{"name": "Go", "vacancies": 2}, {"name": "Rust", "vacancies": 2}]

    version = r["version"]
    r = await client.post("/api/skills", json={"skill": {"name": "Rust"}, "version": version})
    assert r.status_code == 200, r.text
    assert r.json()["stale"] == 3  # the registry changed: everything is re-extracted
    assert "# db" in client.store.path.read_text(encoding="utf-8")
    r = await client.post("/api/skills", json={"skill": {"name": "Go"}, "version": version})
    assert r.status_code == 409
    version = (await client.get("/api/skills")).json()["version"]
    r = await client.put(
        "/api/skills/rust",
        json={"skill": {"name": "Rust", "synonyms": ["postgres"]}, "version": version},
    )
    assert r.status_code == 422 and "уже занят" in str(r.json()["detail"]["errors"])
    r = await client.put(
        "/api/skills/go", json={"skill": {"name": "Go", "not_skill": True}, "version": None}
    )
    assert r.status_code == 404
    r = await client.post("/api/skills", json={"skill": {"name": "Go", "not_skill": True}})
    assert [s["name"] for s in r.json()["skills"]] == ["PostgreSQL", "Rust", "Go"]
    assert (await client.get("/api/skills/unknown")).json() == []

    await vacancies.reextract_stale(db, client.store.load)
    r = (await client.get("/api/skills")).json()
    assert [(s["name"], s["vacancies"]) for s in r["skills"]] == [
        ("PostgreSQL", 1),
        ("Rust", 2),
        ("Go", 0),
    ]
    assert r["stale"] == 0
    r = await client.delete("/api/skills/Go")
    assert [s["name"] for s in r.json()["skills"]] == ["PostgreSQL", "Rust"]

    await vacancies.reextract_stale(db, client.store.load)
    r = await client.put(
        "/api/skill-categories",
        json={"categories": [{"name": "СУБД", "en": "Databases"}], "version": None},
    )
    assert r.status_code == 200, r.text
    assert r.json()["stale"] == 0  # categories do not re-extract vacancies
    r = await client.put(
        "/api/skills/PostgreSQL",
        json={"skill": {"name": "PostgreSQL", "synonyms": ["postgres"], "categories": ["Cloud"]}},
    )
    assert r.status_code == 422 and "неизвестная категория" in str(r.json()["detail"]["errors"])
    r = await client.put(
        "/api/skills/PostgreSQL",
        json={"skill": {"name": "PostgreSQL", "synonyms": ["postgres"], "categories": ["СУБД"]}},
    )
    assert r.json()["skills"][0]["categories"] == ["СУБД"]
    assert r.json()["categories"] == [{"name": "СУБД", "en": "Databases"}]
