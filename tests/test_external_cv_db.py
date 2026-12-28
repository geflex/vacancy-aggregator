"""External CVs, their independent links and application history (spec 058)."""

from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError
from test_cv_db import client  # noqa: F401
from test_cv_library_db import _apply, _library, _setup, _snapshot, _take, _vacancy, fake_latex  # noqa: F401

pytestmark = pytest.mark.db

URL = "/api/cv/external"
FIELDS = {"platform": "hh", "name": "Backend", "link": "https://example.org/cv"}


async def _create(http, **fields):
    response = await http.post(URL, json=FIELDS | fields)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def linked(client, fake_latex):  # noqa: F811
    variant = await _setup(client)
    vid = variant["id"]
    snapshot = (await _take(client, vid, "Published"))["snapshot"]
    return await _create(client, variant_id=vid, snapshot_id=snapshot["id"])


async def test_directory(client):  # noqa: F811
    assert (await client.get(URL)).json() == []
    last = await _create(client, platform="talanto")
    second = await _create(client, name="  Python  ")
    first = await _create(client)
    assert second["name"] == "Python"
    assert first["variant_id"] is None and first["snapshot_id"] is None
    assert (await client.get(URL)).json() == [first, second, last]
    assert (await client.get(URL, params={"platform": "hh"})).json() == [first, second]
    assert (await client.get(URL, params={"platform": "habr"})).json() == []
    assert (await client.post(URL, json=FIELDS | {"name": "  "})).status_code == 422

    path = f"{URL}/{first['id']}"
    assert (await client.delete(path)).is_success
    assert (await client.get(URL)).json() == [second, last]
    assert (await client.delete(path)).status_code == 404
    assert (await client.patch(path, json={"name": "X"})).status_code == 404


async def test_patch_preserves_omitted_fields_and_clears_links_independently(client, linked):  # noqa: F811
    path = f"{URL}/{linked['id']}"
    changes = {"name": "Senior", "link": "https://example.org/new"}
    response = await client.patch(path, json=changes | {"platform": "habr"})
    updated = response.json()
    assert datetime.fromisoformat(updated["updated_at"]) > datetime.fromisoformat(
        linked["updated_at"]
    )
    assert updated == linked | changes | {"updated_at": updated["updated_at"]}

    for field, other in [("variant_id", "snapshot_id"), ("snapshot_id", "variant_id")]:
        cleared = (await client.patch(path, json={field: None})).json()
        assert cleared[field] is None and cleared[other] == linked[other]
        assert (await client.get(URL)).json() == [cleared]
        restored = (await client.patch(path, json={field: linked[field]})).json()
        assert restored[field] == linked[field] and restored[other] == linked[other]


async def test_direct_links_in_lists_details_and_library(client, linked):  # noqa: F811
    vid, sid = linked["variant_id"], linked["snapshot_id"]
    other = await _create(client, name="Python", variant_id=vid)
    badge = {key: linked[key] for key in ("id", "name", "platform")}
    badges = [badge, {"id": other["id"], "name": "Python", "platform": "hh"}]
    for kind, object_id, expected in [("variants", vid, badges), ("snapshots", sid, [badge])]:
        path = f"/api/cv/{kind}"
        assert (await client.get(path)).json()[0]["external_cvs"] == expected
        assert (await client.get(f"{path}/{object_id}")).json()["external_cvs"] == expected

    async def rows():
        page = await _library(client, view="list")
        return {item["key"]: item["external_cvs"] for item in page["items"]}

    assert await rows() == {f"v:{vid}": badges, f"s:{sid}": [badge]}
    await client.patch(f"{URL}/{linked['id']}", json={"variant_id": None})
    assert await rows() == {f"v:{vid}": badges[1:], f"s:{sid}": [badge]}
    await client.delete(f"{URL}/{linked['id']}")
    assert await rows() == {f"v:{vid}": badges[1:], f"s:{sid}": []}


async def test_application_keeps_snapshot_origin(client, linked):  # noqa: F811
    working = (await client.post("/api/cv/variants", json={"name": "Next"})).json()
    path = f"{URL}/{linked['id']}"
    result = await client.patch(path, json={"variant_id": working["id"]})
    assert result.json()["variant_id"] == working["id"]
    # The application form resolves the external entry to its snapshot before submission.
    (selected,) = (await client.get(URL, params={"platform": "hh"})).json()
    app = await _apply(client, 1, cv_snapshot_id=selected["snapshot_id"])
    assert app["cv_snapshot"]["id"] == linked["snapshot_id"]
    assert app["cv_variant"]["id"] == linked["variant_id"]
    assert (await client.delete(path)).is_success
    (snapshot,) = (await client.get("/api/cv/snapshots")).json()
    assert snapshot["id"] == linked["snapshot_id"]
    detail = await _snapshot(client, snapshot["id"])
    assert [a["vacancy_id"] for a in detail["applications"]] == [1]
    assert detail["external_cvs"] == []
    assert (await client.get(f"/api/cv/variants/{working['id']}")).is_success


@pytest.mark.parametrize("target", ["variants", "library"])
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="#338: intervening entry splits links"
)
async def test_non_adjacent_links(client, linked, target):  # noqa: F811
    await _create(client, name="Unrelated")
    second = await _create(
        client,
        platform="talanto",
        variant_id=linked["variant_id"],
        snapshot_id=linked["snapshot_id"],
    )
    if target == "library":
        rows = (await _library(client, view="list"))["items"]
    else:
        rows = (await client.get("/api/cv/variants")).json()
    assert [[cv["id"] for cv in r["external_cvs"]] for r in rows] == [
        [linked["id"], second["id"]]
    ] * (2 if target == "library" else 1)


@pytest.mark.parametrize("kind", ["variant", "snapshot"])
@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="#342: unhandled RESTRICT")
async def test_delete_linked_target(client, linked, kind):  # noqa: F811
    path = f"/api/cv/{kind}s/{linked[kind + '_id']}"
    assert (await client.delete(path)).status_code == 409
    assert (await client.get(path)).is_success
    assert (await client.get(URL)).json() == [linked]


@pytest.mark.parametrize("field", ["variant_id", "snapshot_id"])
@pytest.mark.parametrize("method", ["post", "patch"])
@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="#343: missing target")
async def test_missing_target(client, field, method):  # noqa: F811
    entry = await _create(client)
    if method == "post":
        result = await client.post(URL, json=FIELDS | {field: 999})
    else:
        result = await client.patch(f"{URL}/{entry['id']}", json={"name": "Changed", field: 999})
    assert 400 <= result.status_code < 500
    assert (await client.get(URL)).json() == [entry]


@pytest.mark.parametrize(
    "patch",
    [
        pytest.param(
            {"name": "  "},
            marks=pytest.mark.xfail(strict=True, raises=AssertionError, reason="#344: blank name"),
        ),
        *[
            pytest.param(
                {key: None},
                marks=pytest.mark.xfail(
                    strict=True, raises=IntegrityError, reason="#344: null text"
                ),
            )
            for key in ("name", "link")
        ],
    ],
)
async def test_invalid_patch(client, patch):  # noqa: F811
    entry = await _create(client)
    result = await client.patch(f"{URL}/{entry['id']}", json=patch)
    assert result.status_code == 422
    assert (await client.get(URL)).json() == [entry]


async def test_republish_keeps_old_application(client, linked, db):  # noqa: F811
    vid, old = linked["variant_id"], linked["snapshot_id"]
    await _apply(client, 1, cv_snapshot_id=old)
    edit = await client.patch(f"/api/cv/variants/{vid}", json={"overrides": {"lang": "en"}})
    assert edit.is_success
    new = (await _take(client, vid, "English"))["snapshot"]["id"]
    assert old != new
    assert (await client.get(URL)).json() == [linked]
    updated = await client.patch(f"{URL}/{linked['id']}", json={"snapshot_id": new})
    vacancy = await _vacancy(db, "2", "Python")
    await _apply(client, vacancy, cv_snapshot_id=updated.json()["snapshot_id"])
    assert len((await client.get("/api/cv/snapshots")).json()) == 2
    for sid, vacancy_id in [(old, 1), (new, vacancy)]:
        detail = await _snapshot(client, sid)
        assert [a["vacancy_id"] for a in detail["applications"]] == [vacancy_id]
        assert [e["id"] for e in detail["external_cvs"]] == ([linked["id"]] if sid == new else [])


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="#345: cleanup of linked snapshot")
async def test_cancel_keeps_external_snapshot(client, fake_latex):  # noqa: F811
    variant = await _setup(client)
    app = await _apply(client, 1, cv_variant_id=variant["id"])
    sid = app["cv_snapshot"]["id"]
    entry = await _create(client, snapshot_id=sid)
    assert (await client.delete("/api/vacancies/1/application")).is_success
    snapshot = await _snapshot(client, sid)
    assert snapshot["applications"] == []
    assert [e["id"] for e in snapshot["external_cvs"]] == [entry["id"]]
    assert (await client.get(f"/api/cv/snapshots/{sid}/pdf")).content.startswith(b"%PDF")
