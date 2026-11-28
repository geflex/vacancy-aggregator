"""Resumes in the database and over the API (spec 009)."""

from pathlib import Path

import httpx
import pytest

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.domain.sources import sync_sources

pytestmark = pytest.mark.db

# The scores here are of the plain formula: «few skills» (spec 011 §6.2) is off.
SETTINGS = parse_config(
    "keywords: [python]\nranking: {soften_few_skills: false}\n"
    "sources:\n  - {id: hh, platform: hh}\n",
    Path("settings.yaml"),
).settings
SKILLS = """
skills:
  - {name: FastAPI, synonyms: []}
  - {name: PostgreSQL, synonyms: [postgres]}
  - {name: Kafka, synonyms: []}
  - {name: English, not_skill: true}
"""


def T(ru, en=None):
    return {"ru": ru, "en": en}


PROFILE = {
    "name": T("Иван Петров", "Ivan Petrov"),
    "title": T("Senior Python", "Senior Python"),
    "skill_categories": [
        {"id": "fw", "name": T("Фреймворки", "Frameworks"), "skills": ["FastAPI"]},
        {"id": "db", "name": T("СУБД", "Databases"), "skills": ["PostgreSQL"]},
    ],
    "companies": [
        {
            "id": "acme",
            "name": "Acme",
            "start": "2022-01",
            "end": "2023-12",
            "positions": [
                {"id": "senior", "title": T("Senior-разработчик", "Senior Engineer")},
                {"id": "middle", "title": T("Разработчик", "Engineer")},
            ],
            "stack": ["FastAPI", "PostgreSQL"],
            "achievements": [{"id": "a1", "text": T("Сделал", "Did")}],
        }
    ],
}


# A middle resume: a title and a position of its own (spec 031 §4).
MIDDLE = {
    "title": T("Middle Python", "Middle Python"),
    "companies": {"acme": {"position": "middle"}},
}


@pytest.fixture
async def client(db, tmp_path, monkeypatch):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_resumes,
        get_session,
        get_settings,
        get_skill_store,
    )
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.skills import SkillStore

    path = tmp_path / "skills.yaml"
    path.write_text(SKILLS, encoding="utf-8")
    store = SkillStore(path)
    monkeypatch.setattr(vacancies, "current_registry", store.load)

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_skill_store] = lambda: store
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    app.dependency_overrides[get_settings] = lambda: c.settings
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        item = NormalizedVacancy(
            external_id="1",
            title="Python",
            metadata={"skills": [{"name": "postgres"}, {"name": "Kafka"}, {"name": "Go"}]},
        )
        await vacancies.upsert_vacancy(s, "hh", item, {})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.settings = SETTINGS  # type: ignore[attr-defined]
        yield c


async def test_profile_and_variants(client) -> None:
    empty = (await client.get("/api/cv/profile")).json()
    assert empty["document"]["companies"] == [] and empty["version"] == 1
    r = await client.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
    assert r.status_code == 200, r.text
    assert (
        await client.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
    ).status_code == 409
    bad = await client.put("/api/cv/profile", json={"document": {"companies": [{"id": "x"}]}})
    assert bad.status_code == 422 and bad.json()["detail"]["errors"]

    base = (
        await client.post("/api/cv/variants", json={"name": "Senior", "overrides": {"lang": "ru"}})
    ).json()
    assert base["resolution"]["cv"]["companies"][0]["position"] == "Senior-разработчик"
    child = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "Под вакансию",
                "parent_id": base["id"],
                "vacancy_id": 1,
                "overrides": MIDDLE,
            },
        )
    ).json()
    assert child["inherited"] == {"lang": "ru"} and child["own"] == MIDDLE
    assert child["vacancy"]["title"] == "Python"
    # A cycle is refused.
    r = await client.patch(f"/api/cv/variants/{base['id']}", json={"parent_id": child["id"]})
    assert r.status_code == 422

    skills = (await client.get(f"/api/cv/variants/{child['id']}/vacancy-skills")).json()
    assert [(s["name"], s["status"]) for s in skills] == [
        ("PostgreSQL", "in_cv"),
        ("Kafka", "none"),
        ("Go", "none"),
    ]
    vacancy = (await client.get("/api/vacancies/1")).json()
    assert vacancy["cv_variants"] == [{"id": child["id"], "name": "Под вакансию"}]

    source = await client.get(f"/api/cv/variants/{child['id']}/source")
    assert source.headers["content-type"].startswith("application/x-tex")
    assert "Иван Петров" in source.text and "Разработчик" in source.text
    assert "Ivan_Petrov_Middle_Python.tex" in source.headers["content-disposition"]
    md = await client.get(f"/api/cv/variants/{child['id']}/markdown")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert md.text.startswith("# Иван Петров\n") and "content-disposition" not in md.headers
    assert (await client.get("/api/cv/variants/9999/markdown")).status_code == 404

    listed = (await client.get("/api/cv/variants")).json()
    assert [(v["name"], v["errors"]) for v in listed] == [("Senior", 0), ("Под вакансию", 0)]

    # Deleting the parent flattens the child: its resume stays the same.
    await client.patch(f"/api/cv/variants/{base['id']}", json={"overrides": {"lang": "en"}})
    assert (await client.delete(f"/api/cv/variants/{base['id']}")).status_code == 204
    flat = (await client.get(f"/api/cv/variants/{child['id']}")).json()
    assert flat["parent_id"] is None and flat["own"] == {"lang": "en", **MIDDLE}

    my = (await client.get("/api/cv/skills")).json()
    assert my[0] == {
        "name": "FastAPI",
        "months": 24,
        "years": 2.0,
        "hidden": False,
        "core": False,
    }


async def test_rename_skill_follows(client) -> None:
    await client.put("/api/cv/profile", json={"document": PROFILE})
    v = (
        await client.post(
            "/api/cv/variants",
            json={"name": "x", "overrides": {"hidden_skills": {"FastAPI": True}}},
        )
    ).json()
    r = await client.put("/api/skills/FastAPI", json={"skill": {"name": "Fast API"}})
    assert r.status_code == 200, r.text
    profile = (await client.get("/api/cv/profile")).json()["document"]
    assert profile["companies"][0]["stack"] == ["Fast API", "PostgreSQL"]
    assert profile["skill_categories"][0]["skills"] == ["Fast API"]
    assert (await client.get(f"/api/cv/variants/{v['id']}")).json()["own"] == {
        "skills": {"Fast API": {"hide_in_skills": True}}  # an old-format override, rewritten
    }


async def test_upgrade_documents(db) -> None:
    """Documents written before spec 018 are rewritten once at API start (§4.1)."""
    from sqlalchemy import select

    from vacancy_aggregator.cv.legacy import registry_categories
    from vacancy_aggregator.db.models import CvProfile, CvProfileVersion, CvVariant
    from vacancy_aggregator.domain import cv as domain

    old = {**PROFILE, "hidden_skills": ["PostgreSQL"], "skill_order": ["PostgreSQL", "FastAPI"]}
    del old["skill_categories"]
    raw = {
        "categories": [{"name": "Всё", "en": "All"}],
        "skills": [
            {"name": "FastAPI", "categories": ["Всё"]},
            {"name": "PostgreSQL", "categories": ["Всё"]},
        ],
    }
    async with db.begin() as s:
        s.add(CvProfile(id=1, document=old, version=3))
        s.add(CvProfileVersion(number=2, document=old, document_hash="x"))
        s.add(CvVariant(name="A", overrides={"excluded_skills": {"FastAPI": True}}))
        s.add(CvVariant(name="B", overrides={"extra_skills": {"Go": True}}))  # 018 §3.7
        await s.flush()
        assert await domain.upgrade_documents(s, registry_categories(raw)) == 4
        assert await domain.upgrade_documents(s, registry_categories(raw)) == 0
    async with db.begin() as s:
        row = await s.get(CvProfile, 1)
        assert row is not None and row.version == 3
        assert row.document["skill_options"] == {"PostgreSQL": {"hide_in_skills": True}}
        assert row.document["skill_categories"] == [
            {"id": "Всё", "name": {"ru": "Всё", "en": "All"}, "skills": ["PostgreSQL", "FastAPI"]}
        ]
        assert "skill_order" not in row.document and "hidden_skills" not in row.document
        version = await s.scalar(select(CvProfileVersion))
        assert version is not None and version.document == row.document
        assert version.document_hash == domain.document_hash(row.document)
        variants = {v.name: v.overrides for v in await s.scalars(select(CvVariant))}
        assert variants == {
            "A": {"skills": {"FastAPI": {"exclude": True}}},
            "B": {"core_skills": {"Go": True}, "skills": {"Go": {"hide_in_skills": False}}},
        }


async def test_export_import(client) -> None:
    await client.put("/api/cv/profile", json={"document": PROFILE})
    a = (await client.post("/api/cv/variants", json={"name": "A", "vacancy_id": 1})).json()
    await client.post("/api/cv/variants", json={"name": "B", "parent_id": a["id"]})
    data = (await client.get("/api/cv/export")).json()
    data["variants"][0]["vacancy_id"] = 999  # not here: dropped
    assert (await client.post("/api/cv/import", json=data)).status_code == 204
    listed = (await client.get("/api/cv/variants")).json()
    assert [v["name"] for v in listed] == ["A", "B"]
    assert listed[1]["parent_id"] == listed[0]["id"] and listed[0]["vacancy"] is None


async def test_apply_with_variant(client) -> None:
    await client.put("/api/cv/profile", json={"document": PROFILE})
    v = (
        await client.post("/api/cv/variants", json={"name": "A", "overrides": {"lang": "en"}})
    ).json()
    r = await client.post("/api/vacancies/1/application", data={"cover_letter": ""})
    assert r.status_code == 422
    try:
        r = await client.post("/api/vacancies/1/application", data={"cv_variant_id": str(v["id"])})
    except Exception as exc:  # no browser installed
        pytest.skip(f"no Chromium: {exc}")
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["cv_variant"] == {"id": v["id"], "name": "A"}
    assert app["resume"]["name"] == "Ivan_Petrov_Senior_Python.pdf"
    assert app["resume"]["source_name"] == "Ivan_Petrov_Senior_Python.tex"
    source = (await client.get("/api/vacancies/1/application/resume-source")).text
    assert source.startswith("% The built-in") and "Ivan Petrov" in source
    before = (await client.get("/api/vacancies/1/application/resume")).content
    assert before.startswith(b"%PDF")
    # The snapshot does not follow later edits; deleting the variant keeps the file.
    await client.patch(f"/api/cv/variants/{v['id']}", json={"overrides": {"lang": "ru"}})
    assert (await client.get("/api/vacancies/1/application/resume")).content == before
    await client.delete(f"/api/cv/variants/{v['id']}")
    after = (await client.get("/api/vacancies/1/application")).json()
    assert after["cv_variant"] is None and after["resume"]["size"] == len(before)


async def test_templates(client) -> None:
    await client.put("/api/cv/profile", json={"document": PROFILE})
    listed = (await client.get("/api/cv/templates")).json()
    assert [(t["id"], t["engine"], t["builtin"]) for t in listed] == [
        ("builtin:latex", "latex", True),
        ("builtin:html", "html", True),
        ("builtin:markdown", "markdown", True),
        ("builtin:text", "text", True),
    ]
    r = await client.put("/api/cv/templates/builtin:html", json={"body": "x"})
    assert r.status_code == 422  # built-in ones are read-only
    own = (
        await client.post("/api/cv/templates", json={"name": "Мой", "copy_from": "builtin:html"})
    ).json()
    assert own["engine"] == "html" and not own["builtin"] and "<html" in own["body"]
    body = own["body"].replace("<body>", "<body><p>МОЙ ШАБЛОН</p>")
    r = await client.put(f"/api/cv/templates/{own['id']}", json={"body": body})
    assert r.status_code == 200, r.text
    bad = await client.put(f"/api/cv/templates/{own['id']}", json={"body": "{% for %}"})
    assert bad.status_code == 422 and "строка 1" in bad.json()["detail"]

    overrides = {"layout": {"template": own["id"]}}
    v = (await client.post("/api/cv/variants", json={"name": "A", "overrides": overrides})).json()
    preview = await client.get(f"/api/cv/variants/{v['id']}/preview")
    assert preview.headers["content-type"].startswith("text/html")
    assert "МОЙ ШАБЛОН" in preview.text and "Иван Петров" in preview.text
    source = await client.get(f"/api/cv/variants/{v['id']}/source")
    assert "Ivan_Petrov_Senior_Python.html" in source.headers["content-disposition"]
    # For viewing — inline, as text, not rendered (spec 009 §10).
    shown = await client.get(f"/api/cv/variants/{v['id']}/source", params={"download": "false"})
    assert shown.headers["content-disposition"].startswith("inline")
    assert shown.headers["content-type"].startswith("text/plain")
    assert "МОЙ ШАБЛОН" in shown.text
    # An unsaved text is checked against a variant; errors come with the line.
    check = f"/api/cv/templates/{own['id']}/check"
    r = await client.post(check, json={"body": "<b>{{ cv.name }}</b>", "variant_id": v["id"]})
    assert r.text == "<b>Иван Петров</b>"
    r = await client.post(check, json={"body": "ok\n{{ cv.nope.deeper }}", "variant_id": v["id"]})
    assert r.status_code == 422 and "строка 2" in r.json()["detail"]

    # Export/import keeps the template and the variant's choice of it.
    data = (await client.get("/api/cv/export")).json()
    assert [t["name"] for t in data["templates"]] == ["Мой"]
    assert (await client.post("/api/cv/import", json=data)).status_code == 204
    templates = (await client.get("/api/cv/templates")).json()
    new_id = templates[-1]["id"]
    assert new_id != own["id"] and "МОЙ ШАБЛОН" in templates[-1]["body"]
    variant = (await client.get("/api/cv/variants")).json()[0]
    detail = (await client.get(f"/api/cv/variants/{variant['id']}")).json()
    assert detail["own"] == {"layout": {"template": new_id}}

    # Deleting it moves the variant to the built-in template of the same engine.
    assert (await client.delete(f"/api/cv/templates/{new_id}")).status_code == 204
    detail = (await client.get(f"/api/cv/variants/{variant['id']}")).json()
    assert detail["own"] == {"layout": {"template": "builtin:html"}}
    assert (await client.delete("/api/cv/templates/builtin:latex")).status_code == 422


async def test_pdf_cache(client, monkeypatch) -> None:
    """An unchanged resume is not rebuilt; an edit is (spec 011 §2)."""
    from vacancy_aggregator.cv import latex

    builds = []

    async def build(source: str, timeout_s: float = 0) -> bytes:
        builds.append(source)
        return b"%PDF-1.5\n/Type /Page\n"

    monkeypatch.setattr(latex, "build", build)
    await client.put("/api/cv/profile", json={"document": PROFILE})
    v = (await client.post("/api/cv/variants", json={"name": "A"})).json()
    first = await client.get(f"/api/cv/variants/{v['id']}/pdf")
    again = await client.get(f"/api/cv/variants/{v['id']}/preview")
    assert first.status_code == again.status_code == 200, first.text
    assert (first.headers["x-cv-cache"], again.headers["x-cv-cache"]) == ("miss", "hit")
    assert len(builds) == 1
    await client.patch(f"/api/cv/variants/{v['id']}", json={"overrides": {"lang": "en"}})
    edited = await client.get(f"/api/cv/variants/{v['id']}/pdf")
    assert edited.headers["x-cv-cache"] == "miss" and len(builds) == 2


async def test_feed_ranked_by_skills(client, db) -> None:
    """The feed sorts by the skill match by default; a variant can be ranked by (spec 011 §6)."""
    async with db.begin() as s:
        for external_id, skills in [
            ("2", [{"name": "FastAPI"}, {"name": "PostgreSQL", "min_years": 1}]),
            ("3", []),
            ("4", [{"name": "PostgreSQL", "min_years": 4}, {"name": "Go", "optional": True}]),
        ]:
            item = NormalizedVacancy(
                external_id=external_id, title="Python", metadata={"skills": skills}
            )
            await vacancies.upsert_vacancy(s, "hh", item, {})

    async def feed(**params):
        return (await client.get("/api/vacancies", params=params)).json()

    # No profile: nothing to rank by — newest first, no scores.
    empty = await feed()
    assert [v["id"] for v in empty["items"]] == [4, 3, 2, 1]
    assert {v["match"] for v in empty["items"]} == {None}

    await client.put("/api/cv/profile", json={"document": PROFILE})
    page = await feed()
    # 2: 100; 4: (1·0.5 + 0.5·0) / 1.5 = 33; 1: postgres of postgres/Kafka/Go = 33; 3: none.
    assert [(v["id"], (v["match"] or {}).get("score")) for v in page["items"]] == [
        (2, 100),
        (4, 33),
        (1, 33),
        (3, None),
    ]
    assert page["total"] == 4
    one = page["items"][1]["match"]
    assert one["missing"] == [] and one["short"] == [
        {"name": "PostgreSQL", "years": 2.0, "min_years": 4.0}
    ]
    assert page["items"][2]["match"]["missing"] == ["Kafka", "Go"]
    # Paging by offset.
    first = await feed(limit=3)
    rest = await feed(limit=3, cursor=first["next_cursor"])
    assert [v["id"] for v in first["items"] + rest["items"]] == [2, 4, 1, 3]
    assert rest["next_cursor"] is None
    # Ascending: lowest score first, equal scores oldest first, no score still last.
    up = await feed(order="asc", limit=3)
    rest = await feed(order="asc", limit=3, cursor=up["next_cursor"])
    assert [v["id"] for v in up["items"] + rest["items"]] == [1, 4, 2, 3]
    # Scores are shown with any sort.
    by_date = await feed(sort="published")
    newest = by_date["items"][0]
    assert (newest["id"], newest["match"]["score"]) == (4, 33)
    # A variant with Kafka and Go without years (spec 018 §3.6): all for each, none asked.
    extra = {"core_skills": {"Kafka": True, "Go": True}}
    v = (await client.post("/api/cv/variants", json={"name": "A", "overrides": extra})).json()
    ranked = await feed(rank_by=v["id"])
    assert [(x["id"], x["match"]["score"]) for x in ranked["items"][:2]] == [(2, 100), (1, 100)]
    # A variant that is gone: the profile.
    assert [x["id"] for x in (await feed(rank_by=999))["items"]] == [2, 4, 1, 3]


async def test_feed_filtered_by_match(client, db) -> None:
    """The score range narrows the feed, its total and paging, and the bulk actions (011 §6.7)."""
    async with db.begin() as s:
        for external_id, skills in [
            ("2", [{"name": "FastAPI"}, {"name": "PostgreSQL", "min_years": 1}]),
            ("3", []),
            ("4", [{"name": "PostgreSQL", "min_years": 4}, {"name": "Go", "optional": True}]),
        ]:
            item = NormalizedVacancy(
                external_id=external_id, title="Python", metadata={"skills": skills}
            )
            await vacancies.upsert_vacancy(s, "hh", item, {})

    async def feed(**params):
        return (await client.get("/api/vacancies", params=params)).json()

    async def ids(**params):
        return sorted(v["id"] for v in (await feed(**params))["items"])

    async def bulk(action, **filters):
        body = {"filters": filters, "dry_run": True}
        return (await client.post(f"/api/vacancies/{action}", json=body)).json()["count"]

    # An empty profile has no scores: neither the feed nor the bulk actions are narrowed.
    assert (await feed(match_min=60))["total"] == 4
    assert await bulk("hide", match_min=60) == 4
    assert (await feed(missing="match"))["total"] == 4

    await client.put("/api/cv/profile", json={"document": PROFILE})  # 2: 100; 4, 1: 33; 3: none
    assert await ids(match_min=33) == [1, 2, 4]  # the bound is included, no score is out
    assert await ids(match_min=34) == [2]
    assert await ids(match_max=33) == [1, 4]
    assert await ids(match_min=34, match_max=99) == []
    assert await ids(missing="match") == [3]
    assert await ids(missing="match", match_min=34) == [3]  # «не задано» replaces the range
    for bad in ({"match_min": -1}, {"match_max": 101}):
        assert (await client.get("/api/vacancies", params=bad)).status_code == 422

    # Any sort: the total and the cursor agree with the range.
    for sort in ("match", "published"):
        first = await feed(sort=sort, match_max=33, limit=1)
        rest = await feed(sort=sort, match_max=33, limit=1, cursor=first["next_cursor"])
        assert first["total"] == 2
        assert {v["id"] for v in first["items"] + rest["items"]} == {1, 4}
        assert rest["next_cursor"] is None

    # Scored by «Ранжировать по», like the badge: the variant raises 1 to 100 and 4 to 67.
    extra = {"core_skills": {"Kafka": True, "Go": True}}
    v = (await client.post("/api/cv/variants", json={"name": "A", "overrides": extra})).json()
    assert await ids(match_min=60, rank_by=v["id"]) == [1, 2, 4]

    # The bulk actions touch exactly what the feed shows, with the same score.
    assert await bulk("hide", match_min=34) == 1
    assert await bulk("delete", match_min=34) == 1
    assert await bulk("hide", missing=["match"]) == 1
    assert await bulk("hide", match_min=60, rank_by=v["id"]) == 3
    hidden = {"filters": {"match_min": 34}, "dry_run": False}
    assert (await client.post("/api/vacancies/hide", json=hidden)).json()["count"] == 1
    assert await ids() == [1, 3, 4]


async def test_few_skills_flag(client) -> None:
    """Spec 011 §6.2, criterion 18: the flag softens a vacancy with few skills everywhere."""
    await client.put("/api/cv/profile", json={"document": PROFILE})

    async def scores() -> tuple[int, int]:
        badge = (await client.get("/api/vacancies")).json()["items"][0]["match"]["score"]
        found = (await client.get("/api/vacancies/1/cv-matches")).json()
        return badge, found["profile"]["score"]

    assert await scores() == (33, 33)  # PostgreSQL of PostgreSQL, Kafka, Go
    client.settings = SETTINGS.model_copy(  # type: ignore[attr-defined]
        update={"ranking": SETTINGS.ranking.model_copy(update={"soften_few_skills": True})}
    )
    assert await scores() == (50, 50)  # 1 − 2 / 4
    r = await client.get("/api/vacancies", params={"match_min": 50})
    assert r.json()["total"] == 1


async def test_not_a_skill_in_the_profile(client) -> None:
    """A «not a skill» (spec 007 §3.2) in the profile's stack or core skills breaks neither the
    feed nor `cv-matches` and adds nothing to «my skills» (#216)."""
    company = {**PROFILE["companies"][0], "stack": ["FastAPI", "PostgreSQL", "English"]}
    profile = {**PROFILE, "companies": [company], "core_skills": ["English"]}
    assert (await client.put("/api/cv/profile", json={"document": profile})).status_code == 200
    item = next(x for x in (await client.get("/api/vacancies")).json()["items"] if x["id"] == 1)
    assert item["match"]["score"] == 33  # PostgreSQL of PostgreSQL, Kafka, Go
    found = (await client.get("/api/vacancies/1/cv-matches")).json()
    assert found["profile"]["score"] == 33


async def test_apply_dialog_scores_resumes_with_a_not_a_skill(client) -> None:
    """The apply dialog ranks the variants, documents and snapshots by their `cv-matches` score
    (spec 011 §6.6); a «not a skill» (007 §3.2) in a variant breaks neither the document made
    from it nor the apply (#216)."""
    await client.put("/api/cv/profile", json={"document": PROFILE})
    extra = {"core_skills": {"English": True, "Go": True}}
    v = (await client.post("/api/cv/variants", json={"name": "B", "overrides": extra})).json()
    # A TeX document from the variant: its skill list follows the variant without the «not a skill».
    r = await client.post(
        "/api/cv/documents", json={"origin": "variant", "source_id": v["id"], "vacancy_id": 1}
    )
    assert r.status_code == 201, r.text
    document = r.json()
    assert document["skills"] == {"FastAPI": 2.0, "PostgreSQL": 2.0, "Go": None}

    async def scores() -> tuple[dict[int, int], dict[int, int], list[int | None]]:
        found = (await client.get("/api/vacancies/1/cv-matches")).json()
        return (
            {x["variant_id"]: x["match"]["score"] for x in found["variants"]},
            {x["document_id"]: x["match"]["score"] for x in found["documents"]},
            [x["match"]["score"] if x["match"] else None for x in found["snapshots"]],
        )

    variants, documents, snapshots = await scores()
    assert variants == {v["id"]: 67}  # PostgreSQL and Go, no Kafka
    assert documents == {document["id"]: 67} and snapshots == []
    # The apply saves a snapshot of the variant: the same score in the dialog's list.
    try:
        r = await client.post("/api/vacancies/1/application", data={"cv_variant_id": str(v["id"])})
    except Exception as exc:  # no browser installed
        pytest.skip(f"no Chromium: {exc}")
    assert r.status_code == 201, r.text
    assert (await scores())[2] == [67]


async def test_text_templates(client) -> None:
    """Markdown and TXT through the variant's own templates (spec 010 §4.1)."""
    await client.put("/api/cv/profile", json={"document": PROFILE})
    engines = [t["engine"] for t in (await client.get("/api/cv/templates")).json()]
    assert engines == ["latex", "html", "markdown", "text"]
    copy = {"name": "Мой TXT", "copy_from": "builtin:text"}
    own = (await client.post("/api/cv/templates", json=copy)).json()
    assert own["engine"] == "text"
    body = own["body"].replace("{{ cv.name }}\n", "{{ cv.name }} — МОЙ\n", 1)
    assert (await client.put(f"/api/cv/templates/{own['id']}", json={"body": body})).is_success

    layout = {"text_template": own["id"], "group_by_project": True}
    created = await client.post(
        "/api/cv/variants", json={"name": "A", "overrides": {"layout": layout}}
    )
    v = created.json()
    txt = await client.get(f"/api/cv/variants/{v['id']}/text")
    assert txt.headers["content-type"].startswith("text/plain")
    assert txt.text.startswith("Иван Петров — МОЙ\n")
    md = await client.get(f"/api/cv/variants/{v['id']}/markdown")  # still the built-in one
    assert md.headers["content-type"].startswith("text/markdown")
    assert md.text.startswith("# Иван Петров\n")
    # A template of another output is not used for it: the built-in one is.
    wrong = {"layout": {"markdown_template": own["id"]}}
    w = (await client.post("/api/cv/variants", json={"name": "B", "overrides": wrong})).json()
    assert (await client.get(f"/api/cv/variants/{w['id']}/markdown")).text.startswith("# Иван")

    check = f"/api/cv/templates/{own['id']}/check"
    r = await client.post(check, json={"body": "{{ cv.name }}", "variant_id": v["id"]})
    assert r.headers["content-type"].startswith("text/plain") and r.text == "Иван Петров\n"
    r = await client.post(check, json={"body": "{{ cv.nope.x }}", "variant_id": v["id"]})
    assert r.status_code == 422

    # Deleting it moves the variant to the built-in TXT; the other layout fields stay.
    assert (await client.delete(f"/api/cv/templates/{own['id']}")).status_code == 204
    detail = (await client.get(f"/api/cv/variants/{v['id']}")).json()
    assert detail["own"] == {"layout": {"text_template": "builtin:text", "group_by_project": True}}


async def test_text_outputs_always_show_projects(client) -> None:
    """Markdown and TXT show projects regardless of `show_projects`; the PDF source does not
    (spec 010 §4.1)."""
    company = {
        **PROFILE["companies"][0],
        "projects": [{"id": "p1", "text": T("Платформа", "Platform")}],
    }
    await client.put("/api/cv/profile", json={"document": {**PROFILE, "companies": [company]}})
    hidden = {"companies": {"acme": {"show_projects": False}}}
    v = (await client.post("/api/cv/variants", json={"name": "A", "overrides": hidden})).json()
    assert "Платформа" in (await client.get(f"/api/cv/variants/{v['id']}/markdown")).text
    assert "Платформа" in (await client.get(f"/api/cv/variants/{v['id']}/text")).text
    source = await client.get(f"/api/cv/variants/{v['id']}/source")
    assert "Платформа" not in source.text  # the PDF (LaTeX) hides it


async def test_cv_matches(client, db) -> None:
    """The profile and every variant against a vacancy, as the feed scores them; the variant
    editor's panel lists the position's skills (spec 011 §6.6)."""
    async with db.begin() as s:
        for external_id, skills in [("2", []), ("3", [{"name": "FastAPI"}])]:
            item = NormalizedVacancy(
                external_id=external_id, title="Python", metadata={"skills": skills}
            )
            await vacancies.upsert_vacancy(s, "hh", item, {})

    async def matches(vacancy_id):
        return (await client.get(f"/api/vacancies/{vacancy_id}/cv-matches")).json()

    # No profile, no variants: nothing to score.
    assert await matches(1) == {"profile": None, "variants": [], "snapshots": [], "documents": []}
    assert (await client.get("/api/vacancies/999/cv-matches")).status_code == 404

    await client.put("/api/cv/profile", json={"document": PROFILE})
    extra = {"core_skills": {"Kafka": True, "Go": True}}
    body = {"name": "A", "vacancy_id": 1, "overrides": extra}
    v = (await client.post("/api/cv/variants", json=body)).json()
    found = await matches(1)
    assert found["profile"]["score"] == 33 and found["profile"]["missing"] == ["Kafka", "Go"]
    assert [(x["variant_id"], x["match"]["score"]) for x in found["variants"]] == [(v["id"], 100)]
    # «Не навык» among a variant's core skills (spec 007 §3.2) breaks nothing (#216): no NUL key
    # reaches the score's `jsonb` parameter.
    extra = {"core_skills": {"English": True, "Go": True}}
    other = (
        await client.post(
            "/api/cv/variants", json={"name": "B", "vacancy_id": 1, "overrides": extra}
        )
    ).json()
    found = await matches(1)
    scores = {x["variant_id"]: x["match"]["score"] for x in found["variants"]}
    assert scores == {v["id"]: 100, other["id"]: 67}  # PostgreSQL and Go, no Kafka
    # The same as the feed ranked by the variant.
    feed = (await client.get("/api/vacancies", params={"rank_by": v["id"]})).json()
    assert {x["id"]: x["match"]["score"] for x in feed["items"] if x["match"]}[1] == 100
    # A vacancy without skills: no scores.
    none = await matches(2)
    assert none["profile"] is None
    assert {x["variant_id"]: x["match"] for x in none["variants"]} == {
        v["id"]: None,
        other["id"]: None,
    }

    # Linked with a FastAPI vacancy: the position's skills count, in the score and the panel.
    assert (await client.post("/api/vacancies/1/links", json={"other_id": 3})).status_code == 200
    linked = await matches(1)
    scores = {x["variant_id"]: x["match"]["score"] for x in linked["variants"]}
    # A: PostgreSQL, Kafka, Go, FastAPI; B misses Kafka.
    assert scores == {v["id"]: 100, other["id"]: 75}
    panel = (await client.get(f"/api/cv/variants/{v['id']}/vacancy-skills")).json()
    assert "FastAPI" in [s["name"] for s in panel]
