"""Profile versions, snapshot copies and children, rebase, divergence (spec 017)."""

import copy

import pytest
from sqlalchemy import func, select
from test_cv_db import PROFILE, client  # noqa: F401 — the fixture
from test_cv_library_db import _apply, _library, _vacancy, fake_latex  # noqa: F401

from vacancy_aggregator.db.models import CvProfileVersion, CvSnapshot

pytestmark = pytest.mark.db


def _edited(text: str = "Сделал много") -> dict:
    document = copy.deepcopy(PROFILE)
    document["companies"][0]["achievements"][0]["text"] = {"ru": text, "en": "Did a lot"}
    return document


async def _save(client, document) -> dict:  # noqa: F811
    r = await client.put("/api/cv/profile", json={"document": document})
    assert r.status_code == 200, r.text
    return r.json()


async def _snapshot(client, db) -> tuple[dict, dict]:  # noqa: F811
    """A variant and the snapshot an application made of it."""
    await _save(client, PROFILE)
    variant = (
        await client.post("/api/cv/variants", json={"name": "Senior", "overrides": {"lang": "ru"}})
    ).json()
    app = await _apply(client, 1, cv_variant_id=variant["id"])
    snapshot = (await client.get(f"/api/cv/snapshots/{app['cv_snapshot']['id']}")).json()
    return variant, snapshot


async def _text(client, path: str) -> str:  # noqa: F811
    r = await client.get(f"/api/cv/{path}/text")
    assert r.status_code == 200, r.text
    return r.text


async def test_versions_and_snapshot_base(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    assert snapshot["has_base"] and snapshot["profile_version"]["number"] >= 2
    async with db.begin() as s:
        stored = await s.get(CvSnapshot, snapshot["id"])
        assert stored.overrides == {"lang": "ru"}
        count = await s.scalar(select(func.count()).select_from(CvProfileVersion))
    await _save(client, _edited())
    async with db.begin() as s:
        assert await s.scalar(select(func.count()).select_from(CvProfileVersion)) == count + 1


async def test_copy_as_in_snapshot_and_on_current(client, db) -> None:  # noqa: F811
    variant, snapshot = await _snapshot(client, db)
    sent = await _text(client, f"snapshots/{snapshot['id']}")
    await _save(client, _edited())

    report = (await client.get(f"/api/cv/snapshots/{snapshot['id']}/divergence")).json()
    assert report["has_base"] and not report["same_version"]
    change = report["report"]["changes"][0]
    assert (change["kind"], change["before"], change["after"]) == (
        "changed",
        "Сделал",
        "Сделал много",
    )
    assert report["report"]["text_diff"]

    pinned = (
        await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={"name": "Как было"})
    ).json()
    assert pinned["profile_version"]["id"] == snapshot["profile_version"]["id"]
    assert pinned["profile"]["companies"][0]["achievements"][0]["text"]["ru"] == "Сделал"
    assert pinned["own"] == {"lang": "ru"} and pinned["parent_snapshot"] is None
    assert await _text(client, f"variants/{pinned['id']}") == sent
    divergence = (await client.get(f"/api/cv/variants/{pinned['id']}/divergence")).json()
    assert divergence["pinned"] and divergence["count"] == 1

    current = (
        await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={"base": "current"})
    ).json()
    assert current["profile_version"] is None and current["name"] == "Senior (копия)"
    assert "Сделал много" in await _text(client, f"variants/{current['id']}")
    plain = (await client.get(f"/api/cv/variants/{current['id']}/divergence")).json()
    assert plain == {**plain, "pinned": False, "count": 0}

    # A plain variant cannot be pinned: a new parent drops the pin.
    r = await client.patch(f"/api/cv/variants/{pinned['id']}", json={"parent_id": variant["id"]})
    assert r.json()["profile_version"] is None


async def test_same_version_is_not_pinned(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    report = (await client.get(f"/api/cv/snapshots/{snapshot['id']}/divergence")).json()
    assert report["same_version"] and report["report"]["changes"] == []
    copied = (await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={})).json()
    assert copied["profile_version"] is None


async def test_snapshot_child_and_deletion(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    await _save(client, _edited())
    child = (
        await client.post(
            f"/api/cv/snapshots/{snapshot['id']}/children", json={"name": "Наследник"}
        )
    ).json()
    assert child["parent_snapshot"]["id"] == snapshot["id"] and child["own"] == {}
    assert child["inherited"] == {"lang": "ru"} and child["profile_version"] is not None
    r = await client.patch(
        f"/api/cv/variants/{child['id']}",
        json={"overrides": {"title": {"ru": "Middle", "en": "Middle"}}},
    )
    assert r.json()["resolution"]["cv"]["title"] == "Middle"
    before = await _text(client, f"variants/{child['id']}")

    tree = await _library(client)
    keys = [(i["key"], i["parent_key"]) for i in tree["items"]]
    assert (f"v:{child['id']}", f"s:{snapshot['id']}") in keys
    snap = (await client.get(f"/api/cv/snapshots/{snapshot['id']}")).json()
    assert snap["children"] == [{"id": child["id"], "name": "Наследник"}]

    # Cancelling the application keeps a snapshot that is a base of variants.
    await client.delete("/api/vacancies/1/application")
    assert (await client.get(f"/api/cv/snapshots/{snapshot['id']}")).status_code == 200
    # Deleting it flattens the child: the same resume, on the same profile version.
    assert (await client.delete(f"/api/cv/snapshots/{snapshot['id']}")).status_code == 204
    flat = (await client.get(f"/api/cv/variants/{child['id']}")).json()
    assert flat["parent_snapshot"] is None and flat["own"] == {
        "lang": "ru",
        **{"title": {"ru": "Middle", "en": "Middle"}},
    }
    assert flat["profile_version"] is not None
    assert await _text(client, f"variants/{child['id']}") == before


async def test_rebase(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    await _save(client, _edited())
    pinned = (await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={})).json()
    grandchild = (
        await client.post("/api/cv/variants", json={"name": "Потомок", "parent_id": pinned["id"]})
    ).json()
    assert grandchild["profile_version"]["id"] == pinned["profile_version"]["id"]
    assert grandchild["root_id"] == pinned["id"]
    assert "Сделал много" not in await _text(client, f"variants/{grandchild['id']}")
    # Through any member of the chain: its root moves.
    r = await client.post(f"/api/cv/variants/{grandchild['id']}/rebase")
    assert r.status_code == 200 and r.json()["profile_version"] is None
    assert "Сделал много" in await _text(client, f"variants/{grandchild['id']}")
    assert (await client.post(f"/api/cv/variants/{pinned['id']}/rebase")).status_code == 409


async def test_snapshot_without_base(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    async with db.begin() as s:
        stored = await s.get(CvSnapshot, snapshot["id"])
        stored.overrides = None  # as made before spec 017
        stored.profile_version_id = None
    r = await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={})
    assert r.status_code == 409 and "до версий" in r.json()["detail"]
    detail = (await client.get(f"/api/cv/snapshots/{snapshot['id']}")).json()
    assert not detail["has_base"]
    assert not (await client.get(f"/api/cv/snapshots/{snapshot['id']}/divergence")).json()[
        "has_base"
    ]


async def test_old_versions_are_pruned(client, db, monkeypatch) -> None:  # noqa: F811
    from vacancy_aggregator.domain.cv import profile

    assert profile.KEEP_VERSIONS == 200  # spec 024 §5
    monkeypatch.setattr(profile, "KEEP_VERSIONS", 5)  # where it is read
    _, snapshot = await _snapshot(client, db)
    referenced = snapshot["profile_version"]["id"]
    for i in range(10):
        await _save(client, _edited(f"Версия {i}"))
    async with db.begin() as s:
        ids = list(await s.scalars(select(CvProfileVersion.id)))
    assert len(ids) == 6 and referenced in ids  # the last 5 and the referenced one


async def test_rename_skill_follows_versions(client, db) -> None:  # noqa: F811
    from vacancy_aggregator.domain import cv as cv_domain

    _, snapshot = await _snapshot(client, db)
    async with db.begin() as s:
        await cv_domain.rename_skill(s, "FastAPI", "Fast API")
    async with db.begin() as s:
        version = await s.get(CvProfileVersion, snapshot["profile_version"]["id"])
        assert version.document["companies"][0]["stack"][0] == "Fast API"
        assert version.document_hash == cv_domain.document_hash(version.document)


async def test_export_import(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)
    await _save(client, _edited())
    pinned = (
        await client.post(f"/api/cv/snapshots/{snapshot['id']}/copy", json={"name": "Как было"})
    ).json()
    child = (
        await client.post(
            f"/api/cv/snapshots/{snapshot['id']}/children",
            json={"name": "Наследник", "base": "current"},
        )
    ).json()
    await client.patch(
        f"/api/cv/variants/{child['id']}",
        json={"overrides": {"title": {"ru": "Middle", "en": "Middle"}}},
    )
    sent = await _text(client, f"variants/{pinned['id']}")

    # JSON: the pinned variant keeps its version, the child is flattened onto the base.
    data = (await client.get("/api/cv/export")).json()
    assert (await client.post("/api/cv/import", json=data)).status_code == 204
    by_name = {v["name"]: v for v in (await client.get("/api/cv/variants")).json()}
    restored = (await client.get(f"/api/cv/variants/{by_name['Как было']['id']}")).json()
    assert restored["profile_version"] is not None
    assert await _text(client, f"variants/{restored['id']}") == sent
    flat = (await client.get(f"/api/cv/variants/{by_name['Наследник']['id']}")).json()
    assert flat["parent_snapshot"] is None and flat["own"] == {
        "lang": "ru",
        **{"title": {"ru": "Middle", "en": "Middle"}},
    }

    # zip: the child gets its snapshot back (here — the same snapshot, already in the library).
    child = (
        await client.post(f"/api/cv/snapshots/{snapshot['id']}/children", json={"name": "Снова"})
    ).json()
    archive = await client.get("/api/cv/export", params={"files": "true"})
    r = await client.post(
        "/api/cv/import-archive", files={"archive": ("cv.zip", archive.content, "application/zip")}
    )
    assert r.status_code == 204, r.text
    by_name = {v["name"]: v for v in (await client.get("/api/cv/variants")).json()}
    again = (await client.get(f"/api/cv/variants/{by_name['Снова']['id']}")).json()
    assert again["parent_snapshot"]["id"] == snapshot["id"] and again["own"] == {}
