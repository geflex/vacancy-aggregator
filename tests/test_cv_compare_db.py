"""Comparing resumes over the API (spec 032)."""

import pytest
from test_cv_db import PROFILE, T, client  # noqa: F401 — the fixture

pytestmark = pytest.mark.db


async def _setup(client):  # noqa: F811
    await client.put("/api/cv/profile", json={"document": PROFILE})
    parent = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "Base",
                "overrides": {
                    "lang": "ru",
                    "companies": {"acme": {"achievements": {"a1": {"include": False}}}},
                },
            },
        )
    ).json()
    child = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "For vacancy",
                "parent_id": parent["id"],
                "overrides": {
                    "title": T("Python под вакансию", "Python for the vacancy"),
                    "company_order": ["acme"],
                },
            },
        )
    ).json()
    return parent, child


async def test_two_variants(client) -> None:  # noqa: F811
    parent, child = await _setup(client)
    r = await client.get("/api/cv/compare", params={"left": child["id"], "right": parent["id"]})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["left"]["kind"] == "variant" and data["left"]["id"] == child["id"]
    assert data["left"]["own"]["count"] == 2
    assert data["left"]["inherited"]["count"] == 1  # the parent's hidden achievement
    assert data["right"]["own"]["count"] == 1 and data["right"]["inherited"]["count"] == 0
    assert ("changed", "заголовок") in {(c["kind"], c["what"]) for c in data["report"]["changes"]}
    assert data["lists"][0]["key"] == "companies"
    assert data["text_neutral"]["left"] != data["text_neutral"]["right"]
    assert data["text_own"]["left"] == data["text_neutral"]["left"]
    names = {i["element"] for i in data["left"]["own"]["items"]}
    assert "заголовок" in names


async def test_the_left_variants_base(client) -> None:  # noqa: F811
    parent, child = await _setup(client)
    r = await client.get("/api/cv/compare", params={"left": child["id"], "right": "base"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["right"]["kind"] == "base" and data["right"]["id"] is None
    assert data["right"]["name"] == f"Основа: вариант «{parent['name']}»"
    assert data["right"]["own"]["count"] == 0
    assert data["right"]["inherited"]["count"] == 1
    # The base resume hides the achievement; the child does not change it.
    assert {c["kind"] for c in data["report"]["changes"]} == {"changed"}
    assert "заголовок" in {c["what"] for c in data["report"]["changes"]}


async def test_unknown_and_same_variants(client) -> None:  # noqa: F811
    parent, _ = await _setup(client)
    missing = await client.get("/api/cv/compare", params={"left": 999, "right": "base"})
    assert missing.status_code == 404
    same = await client.get("/api/cv/compare", params={"left": parent["id"], "right": parent["id"]})
    assert same.status_code == 422
    bad = await client.get("/api/cv/compare", params={"left": parent["id"], "right": "nonsense"})
    assert bad.status_code == 422
