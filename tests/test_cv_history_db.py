"""The profile's history: versions, reports, rollback (spec 024)."""

import copy

import pytest
from sqlalchemy import func, select
from test_cv_db import PROFILE, client  # noqa: F401 — the fixture
from test_cv_library_db import _apply, _vacancy, fake_latex  # noqa: F401
from test_cv_versions_db import _edited, _save, _snapshot, _text

from vacancy_aggregator.db.models import CvProfileVersion

pytestmark = pytest.mark.db


async def _versions(client) -> list[dict]:  # noqa: F811
    r = await client.get("/api/cv/profile/versions")
    assert r.status_code == 200, r.text
    return r.json()


async def _restore(client, version_id: int, version: int | None):  # noqa: F811
    return await client.post(
        f"/api/cv/profile/versions/{version_id}/restore", json={"version": version}
    )


async def _three(client) -> list[dict]:  # noqa: F811
    await _save(client, PROFILE)
    await _save(client, _edited("Вторая"))
    await _save(client, _edited("Третья"))
    return await _versions(client)


def _with_second_achievement() -> dict:
    document = copy.deepcopy(PROFILE)
    document["companies"][0]["achievements"].append(
        {"id": "a2", "text": {"ru": "Новое", "en": "New"}}
    )
    return document


OVERRIDES_SECOND = {
    "lang": "ru",
    "companies": {"acme": {"achievements": {"a2": {"text": {"ru": "Правка"}}}}},
}


async def test_list_newest_first_with_summary(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    assert len(versions) == 3
    assert [v["is_current"] for v in versions] == [True, False, False]
    assert versions[0]["number"] > versions[1]["number"] > versions[2]["number"]
    assert versions[0]["change_count"] == 1 and versions[0]["sections"] == ["Опыт"]
    assert versions[0]["previous_id"] == versions[1]["id"]
    assert versions[2]["previous_id"] is None and versions[2]["change_count"] == 0
    assert not versions[0]["restorable"] and versions[1]["restorable"]
    assert "document" not in versions[0]


async def test_diff_against_previous_and_other(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    body = (await client.get(f"/api/cv/profile/versions/{versions[0]['id']}/diff")).json()
    assert body["against_number"] == versions[1]["number"]
    [change] = body["report"]["changes"]
    assert (change["before"], change["after"]) == ("Вторая", "Третья")
    assert change["what"].endswith("(RU)")

    other = await client.get(
        f"/api/cv/profile/versions/{versions[0]['id']}/diff",
        params={"against": versions[2]["id"]},
    )
    assert other.json()["report"]["changes"][0]["before"] == "Сделал"


async def test_oldest_version_has_no_report(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    body = (await client.get(f"/api/cv/profile/versions/{versions[2]['id']}/diff")).json()
    assert body["report"] is None and body["against_number"] is None


async def test_restore_makes_a_new_version(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    target = versions[2]
    profile = (await client.get("/api/cv/profile")).json()
    r = await _restore(client, target["id"], profile["version"])
    assert r.status_code == 200, r.text
    assert r.json()["version"] == profile["version"] + 1

    after = await _versions(client)
    assert len(after) == 4
    assert after[0]["restored_from"] == target["number"] and after[0]["is_current"]
    assert after[0]["number"] > versions[0]["number"]
    assert [v["id"] for v in after[1:]] == [v["id"] for v in versions]

    now = (await client.get("/api/cv/profile")).json()["document"]
    stored = (await client.get(f"/api/cv/profile/versions/{target['id']}")).json()["document"]
    assert now == stored

    # A rollback is an ordinary version: it can be rolled back too.
    again = await _restore(client, versions[0]["id"], r.json()["version"])
    assert again.status_code == 200, again.text
    assert (await client.get("/api/cv/profile")).json()["document"] == (
        await client.get(f"/api/cv/profile/versions/{versions[0]['id']}")
    ).json()["document"]


async def test_restore_with_stale_counter_is_refused(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    profile = (await client.get("/api/cv/profile")).json()
    r = await _restore(client, versions[2]["id"], profile["version"] - 1)
    assert r.status_code == 409
    assert (await client.get("/api/cv/profile")).json() == profile
    assert len(await _versions(client)) == 3


async def test_restore_to_the_same_document_is_refused(client, db) -> None:  # noqa: F811
    versions = await _three(client)
    r = await _restore(client, versions[0]["id"], None)
    assert r.status_code == 409
    assert len(await _versions(client)) == 3


async def test_old_document_without_a_newer_default_is_the_same(client, db) -> None:  # noqa: F811
    from vacancy_aggregator.domain import cv as cv_domain

    await _save(client, PROFILE)
    await _save(client, _edited("Другое"))
    await _save(client, PROFILE)
    oldest = (await _versions(client))[-1]
    async with db.begin() as s:
        version = await s.get(CvProfileVersion, oldest["id"])
        document = {k: v for k, v in version.document.items() if k != "core_skills"}
        version.document = document
        version.document_hash = cv_domain.document_hash(document)

    assert not (await _versions(client))[-1]["restorable"]
    assert (await _restore(client, oldest["id"], None)).status_code == 409


async def test_unknown_version(client, db) -> None:  # noqa: F811
    assert (await client.get("/api/cv/profile/versions/999/diff")).status_code == 404
    assert (await _restore(client, 999, None)).status_code == 404


async def test_a_b_a_makes_three_versions(client, db) -> None:  # noqa: F811
    _, snapshot = await _snapshot(client, db)  # on A
    await _save(client, _edited("B"))
    await _save(client, PROFILE)
    versions = await _versions(client)
    assert len(versions) == 3 and versions[0]["is_current"]
    assert not versions[2]["restorable"]  # the first A equals the current one

    report = (await client.get(f"/api/cv/snapshots/{snapshot['id']}/divergence")).json()
    assert report["same_version"] and report["report"]["changes"] == []
    copied = await client.post(
        f"/api/cv/snapshots/{snapshot['id']}/copy", json={"name": "Копия", "base": "snapshot"}
    )
    assert copied.status_code == 201, copied.text
    assert copied.json()["profile_version"] is None  # nothing to pin: the document is current


async def test_save_without_changes_makes_no_version(client, db) -> None:  # noqa: F811
    await _save(client, PROFILE)
    async with db.begin() as s:
        count = await s.scalar(select(func.count()).select_from(CvProfileVersion))
    await _save(client, PROFILE)
    async with db.begin() as s:
        assert await s.scalar(select(func.count()).select_from(CvProfileVersion)) == count


async def test_restore_leaves_snapshots_and_pinned_alone(client, db) -> None:  # noqa: F811
    variant, snapshot = await _snapshot(client, db)
    snapshot_text = await _text(client, f"snapshots/{snapshot['id']}")
    await _save(client, _edited("Правленое"))
    pinned = (
        await client.post(
            f"/api/cv/snapshots/{snapshot['id']}/copy",
            json={"name": "Закреплённый", "base": "snapshot"},
        )
    ).json()
    pinned_text = await _text(client, f"variants/{pinned['id']}")
    plain_before = await _text(client, f"variants/{variant['id']}")
    assert "Правленое" in plain_before

    versions = await _versions(client)
    assert (await _restore(client, versions[-1]["id"], None)).status_code == 200
    assert await _text(client, f"snapshots/{snapshot['id']}") == snapshot_text
    assert await _text(client, f"variants/{pinned['id']}") == pinned_text
    plain_after = await _text(client, f"variants/{variant['id']}")
    assert "Правленое" not in plain_after and "Сделал" in plain_after  # follows the profile


async def test_preview_lists_affected_variants(client, db) -> None:  # noqa: F811
    await _save(client, PROFILE)
    await _save(client, _with_second_achievement())
    affected = (
        await client.post("/api/cv/variants", json={"name": "Задет", "overrides": OVERRIDES_SECOND})
    ).json()
    clean = (
        await client.post("/api/cv/variants", json={"name": "Цел", "overrides": {"lang": "ru"}})
    ).json()

    versions = await _versions(client)
    url = f"/api/cv/profile/versions/{versions[-1]['id']}/restore-preview"
    body = (await client.get(url)).json()
    assert [c["kind"] for c in body["report"]["changes"]] == ["removed"]
    assert [(v["id"], v["name"]) for v in body["variants"]] == [(affected["id"], "Задет")]
    assert body["variants"][0]["orphans"] >= 1
    assert clean["id"] not in [v["id"] for v in body["variants"]]


async def test_preview_skips_pinned_variants(client, db) -> None:  # noqa: F811
    await _save(client, PROFILE)
    await _save(client, _with_second_achievement())
    variant = (
        await client.post(
            "/api/cv/variants", json={"name": "Основа", "overrides": OVERRIDES_SECOND}
        )
    ).json()
    app = await _apply(client, 1, cv_variant_id=variant["id"], allow_single_language="true")
    await _save(client, _edited("Другое"))  # drops a2 too; the pinned one stays on its version
    pinned = (
        await client.post(
            f"/api/cv/snapshots/{app['cv_snapshot']['id']}/copy",
            json={"name": "Закреплён", "base": "snapshot"},
        )
    ).json()
    assert pinned["profile_version"] is not None

    versions = await _versions(client)
    url = f"/api/cv/profile/versions/{versions[-1]['id']}/restore-preview"
    body = (await client.get(url)).json()
    assert pinned["id"] not in [v["id"] for v in body["variants"]]
