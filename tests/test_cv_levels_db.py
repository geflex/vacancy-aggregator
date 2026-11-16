"""Resumes without levels in the database: the start step, the usage badge (spec 031)."""

import copy
from datetime import date

import pytest
from sqlalchemy import select
from test_cv_db import client  # noqa: F401 — the fixture
from test_cv_levels import OLD, REGISTRY, T

from vacancy_aggregator.cv.levels import profile_has_levels
from vacancy_aggregator.cv.model import Profile, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import CvProfile, CvProfileVersion, CvSnapshot, CvVariant
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain.cv_library.common import note_with_level

pytestmark = pytest.mark.db

TODAY = date(2026, 11, 16)


async def _old_documents(s, doc: dict) -> dict[str, int]:
    version = CvProfileVersion(number=2, document=doc, document_hash="x")
    s.add(CvProfile(id=1, document=doc, version=3))
    s.add(version)
    await s.flush()
    snapshot = CvSnapshot(
        name="Отклик",
        pdf_name="cv.pdf",
        pdf_path="x.pdf",
        pdf_size=1,
        overrides={"level": "lead", "lang": "ru"},
        profile_version_id=version.id,
    )
    s.add(snapshot)
    await s.flush()
    middle = CvVariant(name="Middle", overrides={"level": "middle", "lang": "ru"})
    s.add(middle)
    await s.flush()
    lead = CvVariant(name="Lead", parent_id=middle.id, overrides={"level": "lead"})
    heir = CvVariant(name="Наследник", parent_snapshot_id=snapshot.id, overrides={"lang": "en"})
    s.add_all([lead, heir])
    await s.flush()
    return {"snapshot": snapshot.id, "middle": middle.id, "lead": lead.id, "heir": heir.id}


async def test_drop_levels(db) -> None:
    async with db.begin() as s:
        ids = await _old_documents(s, OLD)
        # The profile, its version, the snapshot base, two variants; the heir needs nothing new.
        assert await domain.drop_levels(s, REGISTRY, TODAY) == 5
        assert await domain.drop_levels(s, REGISTRY, TODAY) == 0
        profile = await s.get(CvProfile, 1)
        assert not profile_has_levels(profile.document)
        [version] = await s.scalars(select(CvProfileVersion))
        assert not profile_has_levels(version.document) and version.document_hash != "x"
        snapshot = await s.get(CvSnapshot, ids["snapshot"])
        assert "level" not in snapshot.overrides
        lead = await s.get(CvVariant, ids["lead"])
        middle = await s.get(CvVariant, ids["middle"])
        heir = await s.get(CvVariant, ids["heir"])
        current = Profile.model_validate(profile.document)
        res = resolve(current, merge(middle.overrides, lead.overrides), REGISTRY, TODAY)
        assert res.cv.companies[0].position == "Ведущий разработчик"
        assert {a.id for a in res.cv.companies[0].achievements} == {"a-lead", "a-all", "a-grade"}
        # The snapshot's child: over the lead base it is the lead resume in English.
        res = resolve(current, merge(snapshot.overrides, heir.overrides), REGISTRY, TODAY)
        assert res.cv.lang == "en" and res.cv.companies[0].position == "Lead Software Engineer"


async def test_drop_levels_refuses_a_changed_resume(db) -> None:
    doc = copy.deepcopy(OLD)
    doc["education"] = [{"id": "e", "name": T("Школа {grade}", "School {grade}"), "end": 2010}]
    async with db.begin() as s:
        await _old_documents(s, doc)
        with pytest.raises(domain.LevelsCheckFailed) as failed:
            await domain.drop_levels(s, REGISTRY, TODAY)
        assert any("вариант «Middle»" in p for p in failed.value.problems)
        assert profile_has_levels((await s.get(CvProfile, 1)).document)  # nothing written


def test_note_with_level() -> None:
    assert note_with_level("", "senior") == "Уровень: senior"
    assert note_with_level("Мой\n", "lead") == "Мой\nУровень: lead"
    assert note_with_level("Мой", None) == "Мой"


async def test_profile_usage(client) -> None:  # noqa: F811
    from test_cv_db import PROFILE

    profile = copy.deepcopy(PROFILE)
    profile["companies"][0]["achievements"][0]["wordings"] = [
        {"id": "w1", "label": "кратко", "text": T("Сд.", "D.")}
    ]
    assert (await client.put("/api/cv/profile", json={"document": profile})).status_code == 200
    a = (await client.post("/api/cv/variants", json={"name": "A", "overrides": {}})).json()
    chosen = {
        "companies": {"acme": {"position": "middle", "achievements": {"a1": {"wording": "w1"}}}}
    }
    b = (await client.post("/api/cv/variants", json={"name": "B", "overrides": chosen})).json()
    hidden = {"companies": {"acme": {"achievements": {"a1": {"include": False}}}}}
    await client.post("/api/cv/variants", json={"name": "C", "overrides": hidden})
    usage = (await client.get("/api/cv/profile/usage")).json()
    a1 = usage["achievements"]["a1"]
    assert [v["name"] for v in a1["variants"]] == ["A", "B"]
    assert a1["wordings"] == {
        "main": [{"id": a["id"], "name": "A"}],
        "w1": [{"id": b["id"], "name": "B"}],
    }
    positions = usage["positions"]["acme"]
    assert [v["name"] for v in positions["senior"]] == ["A", "C"]
    assert [v["name"] for v in positions["middle"]] == ["B"]
