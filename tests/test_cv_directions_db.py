"""Resume directions over the API (spec 031): «Сделать основным», deleting, the library filter,
renaming a specialization."""

import httpx
import pytest

pytestmark = pytest.mark.db

SKILLS = """
skills:
  - {name: FastAPI, synonyms: []}
  - {name: React, synonyms: []}
"""
SPECIALIZATIONS = """
specializations:
  - {name: Backend, synonyms: []}
  - {name: Fullstack, synonyms: []}
"""


def T(ru, en=None):
    return {"ru": ru, "en": en}


PROFILE = {
    "name": T("Иван Петров", "Ivan Petrov"),
    "levels": {"senior": {"position": T("Разработчик", "Engineer"), "title": T("{direction}")}},
    "skill_categories": [{"id": "fw", "name": T("Фреймворки"), "skills": ["FastAPI", "React"]}],
    "skill_options": {"React": {"exclude": True}},
    "companies": [
        {
            "id": "acme",
            "name": "Acme",
            "start": "2022-01",
            "end": "2023-12",
            "positions": [{"level": "senior", "by_direction": {"fs": T("Фулстек")}}],
            "stack": ["FastAPI", "React"],
            "achievements": [
                {"id": "a1", "text": T("Сделал API")},
                {"id": "a2", "text": T("Сделал UI"), "directions": ["fs"]},
            ],
        }
    ],
    "directions": [
        {"id": "be", "specialization": "Backend", "title": T("Python-разработчик")},
        {
            "id": "fs",
            "specialization": "Fullstack",
            "title": T("Фулстек-разработчик"),
            "skill_options": {"React": {"exclude": False}},
        },
    ],
}


@pytest.fixture
async def client(db, tmp_path):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_resumes,
        get_session,
        get_skill_store,
        get_specialization_store,
    )
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.skills import SkillStore
    from vacancy_aggregator.specializations import SpecializationStore

    (tmp_path / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    (tmp_path / "specializations.yaml").write_text(SPECIALIZATIONS, encoding="utf-8")
    skills = SkillStore(tmp_path / "skills.yaml")
    specializations = SpecializationStore(tmp_path / "specializations.yaml")

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: skills
    app.dependency_overrides[get_specialization_store] = lambda: specializations
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _cv(client, vid: int) -> dict:
    return (await client.get(f"/api/cv/variants/{vid}")).json()["resolution"]["cv"]


async def test_make_base_and_delete(client) -> None:
    r = await client.put("/api/cv/profile", json={"document": PROFILE})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    be = (await client.post("/api/cv/variants", json={"name": "Бэкенд"})).json()
    fs = (
        await client.post(
            "/api/cv/variants", json={"name": "Фулстек", "overrides": {"direction": "fs"}}
        )
    ).json()
    before = {v: await _cv(client, v) for v in (be["id"], fs["id"])}
    assert before[fs["id"]]["title"] == "Фулстек-разработчик"
    assert before[fs["id"]]["companies"][0]["position"] == "Фулстек"
    assert before[be["id"]]["direction"] == "Backend"

    # A stale profile version is refused; a dry run changes nothing.
    r = await client.post("/api/cv/profile/directions/fs/base", params={"version": version - 1})
    assert r.status_code == 409
    r = await client.post(
        "/api/cv/profile/directions/fs/base", params={"dry_run": True, "version": version}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"rewritten": ["Бэкенд"], "changed": [], "profile": None}
    assert (await client.get("/api/cv/profile")).json()["version"] == version

    r = await client.post("/api/cv/profile/directions/fs/base")
    assert r.status_code == 200, r.text
    doc = r.json()["profile"]["document"]
    assert [d["id"] for d in doc["directions"]] == ["fs", "be"]
    for vid, cv in before.items():
        assert await _cv(client, vid) == cv

    r = await client.delete("/api/cv/profile/directions/be")
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == []
    for vid, cv in before.items():
        now = await _cv(client, vid)
        assert {**now, "direction": None, "direction_title": None} == {
            **cv,
            "direction": None,
            "direction_title": None,
        }
    r = await client.delete("/api/cv/profile/directions/nope")
    assert r.status_code == 422


async def test_library_filter_and_rename(client) -> None:
    await client.put("/api/cv/profile", json={"document": PROFILE})
    fs = (
        await client.post(
            "/api/cv/variants", json={"name": "Фулстек", "overrides": {"direction": "fs"}}
        )
    ).json()
    await client.post("/api/cv/variants", json={"name": "Бэкенд"})
    upload = await client.post(
        "/api/cv/files",
        files={"file": ("cv.pdf", b"%PDF-1.4 x", "application/pdf")},
        data={"direction": "Fullstack"},
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["direction"] == "Fullstack"

    page = (await client.get("/api/cv/library", params={"directions": "fullstack"})).json()
    names = {i["name"]: i["direction"] for i in page["items"]}
    assert names == {"Фулстек": "Fullstack", "cv": "Fullstack"}

    r = await client.put(
        "/api/specializations/Fullstack", json={"specialization": {"name": "Full-stack"}}
    )
    assert r.status_code == 200, r.text
    doc = (await client.get("/api/cv/profile")).json()["document"]
    assert doc["directions"][1]["specialization"] == "Full-stack"
    assert (await _cv(client, fs["id"]))["direction"] == "Full-stack"
    file = (await client.get(f"/api/cv/files/{upload.json()['id']}")).json()
    assert file["direction"] == "Full-stack"
