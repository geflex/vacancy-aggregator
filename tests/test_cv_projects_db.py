"""The variant's show_projects moved onto companies (spec 010 §5)."""

import copy
from datetime import date

import pytest
from test_cv_db import PROFILE, T

from vacancy_aggregator.cv.model import Profile, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import CvProfile, CvProfileVersion, CvSnapshot, CvVariant
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.skills.registry import parse_registry

pytestmark = pytest.mark.db

TODAY = date(2026, 11, 19)
REGISTRY = parse_registry({"skills": [{"name": "FastAPI"}, {"name": "PostgreSQL"}]})

DOC = copy.deepcopy(PROFILE)
DOC["companies"][0]["projects"] = [{"id": "p1", "text": T("Платформа", "Platform")}]


async def _documents(s, doc: dict) -> dict[str, int]:
    version = CvProfileVersion(number=2, document=doc, document_hash="x")
    s.add(CvProfile(id=1, document=doc, version=3))
    s.add(version)
    await s.flush()
    snapshot = CvSnapshot(
        name="Отклик",
        pdf_name="cv.pdf",
        pdf_path="x.pdf",
        pdf_size=1,
        overrides={"show_projects": False, "lang": "ru"},
        profile_version_id=version.id,
    )
    s.add(snapshot)
    await s.flush()
    parent = CvVariant(name="Base", overrides={"show_projects": False})
    s.add(parent)
    await s.flush()
    child = CvVariant(name="Child", parent_id=parent.id, overrides={"lang": "en"})
    heir = CvVariant(name="Heir", parent_snapshot_id=snapshot.id, overrides={"lang": "ru"})
    s.add_all([child, heir])
    await s.flush()
    return {"snapshot": snapshot.id, "parent": parent.id, "child": child.id, "heir": heir.id}


async def test_move_show_projects(db) -> None:
    async with db.begin() as s:
        ids = await _documents(s, DOC)
        # The base variant and the snapshot base; the child and the heir carry nothing of their own.
        assert await domain.move_show_projects(s) == 2
        assert await domain.move_show_projects(s) == 0
        profile = Profile.model_validate(DOC)
        parent = await s.get(CvVariant, ids["parent"])
        child = await s.get(CvVariant, ids["child"])
        snapshot = await s.get(CvSnapshot, ids["snapshot"])
        heir = await s.get(CvVariant, ids["heir"])
        assert parent is not None and child is not None
        assert snapshot is not None and heir is not None
        assert parent.overrides == {"companies": {"acme": {"show_projects": False}}}
        assert snapshot.overrides == {"lang": "ru", "companies": {"acme": {"show_projects": False}}}
        # The resumes are the same as with the legacy value: projects hidden, achievements kept.
        for merged in (
            parent.overrides,
            merge(parent.overrides, child.overrides),
            merge(snapshot.overrides, heir.overrides),
        ):
            res = resolve(profile, merged, REGISTRY, TODAY)
            assert res.cv.companies[0].projects == []
            assert [a.id for a in res.cv.companies[0].achievements] == ["a1"]
