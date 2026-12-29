"""The resume library: snapshots, files, filters, copying, export (spec 016)."""

import copy

import pytest
from test_cv_db import PROFILE, SKILLS, client  # noqa: F401 — the fixture

from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.cv import latex
from vacancy_aggregator.cv.model import merge
from vacancy_aggregator.domain import vacancies

pytestmark = pytest.mark.db

assert SKILLS


@pytest.fixture(autouse=True)
def fake_latex(monkeypatch):
    async def build(source: str, timeout_s: float = 0) -> bytes:
        return b"%PDF-1.5\n" + source.encode()[-200:]

    monkeypatch.setattr(latex, "build", build)


async def _vacancy(db, external_id: str, title: str) -> int:
    async with db.begin() as s:
        item = NormalizedVacancy(external_id=external_id, title=title, metadata={})
        return (await vacancies.upsert_vacancy(s, "hh", item, {})).vacancy_id


async def _apply(client, vacancy_id: int, **data) -> dict:  # noqa: F811
    files = data.pop("files", None)
    r = await client.post(
        f"/api/vacancies/{vacancy_id}/application",
        data={k: str(v) for k, v in data.items()},
        files=files,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _library(client, **params) -> dict:  # noqa: F811
    r = await client.get("/api/cv/library", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def _setup(client) -> dict:  # noqa: F811
    await client.put("/api/cv/profile", json={"document": PROFILE})
    return (
        await client.post("/api/cv/variants", json={"name": "Senior", "overrides": {"lang": "ru"}})
    ).json()


async def _no_english(http) -> None:
    """A profile whose achievement has no English text: the second version cannot build (033)."""
    broken = copy.deepcopy(PROFILE)
    broken["companies"][0]["achievements"][0]["text"]["en"] = None
    assert (await http.put("/api/cv/profile", json={"document": broken})).status_code == 200


async def test_snapshot_on_apply(client, db, tmp_path) -> None:  # noqa: F811
    variant = await _setup(client)
    v2 = await _vacancy(db, "2", "Go")
    v3 = await _vacancy(db, "3", "Rust")
    app = await _apply(client, 1, cv_variant_id=variant["id"])
    snapshot_id = app["cv_snapshot"]["id"]
    assert app["cv_variant"]["id"] == variant["id"] and app["cv_snapshot"]["name"] == "Senior"
    snapshot = (await client.get(f"/api/cv/snapshots/{snapshot_id}")).json()
    assert snapshot["lang"] == "ru" and "level" not in snapshot
    assert [a["lang"] for a in snapshot["alternates"]] == ["en"]  # spec 033 §4
    assert [a["vacancy_id"] for a in snapshot["applications"]] == [1]
    markdown = (await client.get(f"/api/cv/snapshots/{snapshot_id}/markdown")).text
    pdf = (await client.get(f"/api/cv/snapshots/{snapshot_id}/pdf")).content
    assert "Иван Петров" in markdown and pdf.startswith(b"%PDF")
    # The second language is whole: its own Markdown and PDF, and on request only.
    alt_markdown = (await client.get(f"/api/cv/snapshots/{snapshot_id}/markdown?lang=en")).text
    alt_pdf = (await client.get(f"/api/cv/snapshots/{snapshot_id}/pdf?lang=en")).content
    assert "Ivan Petrov" in alt_markdown and "Иван Петров" not in alt_markdown
    assert alt_pdf.startswith(b"%PDF") and alt_pdf != pdf
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}/text?lang=de")).status_code == 404

    # The same variant unchanged: the same snapshot.
    again = await _apply(client, v2, cv_variant_id=variant["id"])
    assert again["cv_snapshot"]["id"] == snapshot_id
    # The variant stays editable; edits do not touch the snapshot, the next application
    # makes a new one.
    r = await client.patch(f"/api/cv/variants/{variant['id']}", json={"overrides": {"lang": "en"}})
    assert r.status_code == 200
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}/markdown")).text == markdown
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}/pdf")).content == pdf
    third = await _apply(client, v3, cv_variant_id=variant["id"])
    assert third["cv_snapshot"]["id"] != snapshot_id
    # The variant is English now: the main version is, the second one is Russian.
    third_snapshot = (await client.get(f"/api/cv/snapshots/{third['cv_snapshot']['id']}")).json()
    assert third_snapshot["lang"] == "en"
    assert [a["lang"] for a in third_snapshot["alternates"]] == ["ru"]

    # Only the name of a snapshot changes.
    r = await client.patch(f"/api/cv/snapshots/{snapshot_id}", json={"name": "Отправленное"})
    assert r.json()["name"] == "Отправленное" and len(r.json()["applications"]) == 2

    # Cancelling one of two applications keeps the snapshot, the last one removes it and its
    # files (no application or library item needs them).
    await client.delete(f"/api/vacancies/{v2}/application")
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}")).status_code == 200
    await client.delete("/api/vacancies/1/application")
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}")).status_code == 404
    uploads = {p.name for p in (tmp_path / "uploads").iterdir()}
    assert len(uploads) == 4  # the third application's PDF and source, both languages


async def test_apply_with_snapshot(client, db) -> None:  # noqa: F811
    variant = await _setup(client)
    v2 = await _vacancy(db, "2", "Go")
    first = await _apply(client, 1, cv_variant_id=variant["id"])
    snapshot_id = first["cv_snapshot"]["id"]
    await client.patch(f"/api/cv/variants/{variant['id']}", json={"overrides": {"lang": "en"}})
    second = await _apply(client, v2, cv_snapshot_id=snapshot_id)
    assert second["cv_snapshot"]["id"] == snapshot_id
    assert second["cv_variant"]["id"] == variant["id"]
    assert second["resume"]["name"] == first["resume"]["name"]
    # Deleting the snapshot from the library keeps the applications' files.
    assert (await client.delete(f"/api/cv/snapshots/{snapshot_id}")).status_code == 204
    after = (await client.get(f"/api/vacancies/{v2}/application")).json()
    assert after["cv_snapshot"] is None
    r = await client.get(f"/api/vacancies/{v2}/application/resume")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = await client.post(
        "/api/vacancies/1/application", data={"cv_variant_id": "1", "cv_snapshot_id": "1"}
    )
    assert r.status_code == 422


async def test_files(client, db, tmp_path) -> None:  # noqa: F811
    v2 = await _vacancy(db, "2", "Go")
    v3 = await _vacancy(db, "3", "Rust")
    upload = {"resume": ("cv.pdf", b"%PDF-1.4 mine", "application/pdf")}
    first = await _apply(client, 1, files=upload)
    file_id = first["cv_file"]["id"]
    assert first["cv_file"]["name"] == "cv"
    # The same content uploaded again: the same library file.
    second = await _apply(client, v2, files={"resume": ("other.pdf", b"%PDF-1.4 mine", "x")})
    assert second["cv_file"]["id"] == file_id
    third = await _apply(client, v3, cv_file_id=file_id)
    assert third["resume"]["name"] == "cv.pdf"
    item = (await client.get(f"/api/cv/files/{file_id}")).json()
    assert len(item["applications"]) == 3 and item["origin"] == "application"
    assert len(list((tmp_path / "uploads").iterdir())) == 1

    r = await client.patch(f"/api/cv/files/{file_id}", json={"lang": "en"})
    assert r.json()["lang"] == "en" and "level" not in r.json()
    assert (await client.patch(f"/api/cv/files/{file_id}", json={"lang": "de"})).status_code == 422

    for vacancy_id in (1, v2):
        await client.delete(f"/api/vacancies/{vacancy_id}/application")
    assert (await client.get(f"/api/cv/files/{file_id}")).status_code == 200
    # Uploaded with an application and left without them: removed with the last one.
    await client.delete(f"/api/vacancies/{v3}/application")
    assert (await client.get(f"/api/cv/files/{file_id}")).status_code == 404
    assert list((tmp_path / "uploads").iterdir()) == []

    # Uploaded in the library: stays without applications.
    r = await client.post(
        "/api/cv/files",
        files={"file": ("base.docx", b"docx", "application/msword")},
        data={"name": "База", "lang": "ru"},
    )
    assert r.status_code == 201, r.text
    lib = r.json()
    await _apply(client, 1, cv_file_id=lib["id"])
    await client.delete("/api/vacancies/1/application")
    assert (await client.get(f"/api/cv/files/{lib['id']}")).json()["origin"] == "upload"
    download = await client.get(f"/api/cv/files/{lib['id']}/download")
    assert download.content == b"docx"
    bad = await client.post("/api/cv/files", files={"file": ("x.exe", b"MZ", "x")})
    assert bad.status_code == 422


async def test_vacancy_deletion_releases(client, db, tmp_path) -> None:  # noqa: F811
    variant = await _setup(client)
    app = await _apply(client, 1, cv_variant_id=variant["id"])
    r = await client.delete("/api/vacancies/1")
    assert r.status_code == 204
    assert (await client.get(f"/api/cv/snapshots/{app['cv_snapshot']['id']}")).status_code == 404
    assert list((tmp_path / "uploads").iterdir()) == []


async def test_backfill(client, db, tmp_path) -> None:  # noqa: F811
    """Applications made before the library get a snapshot or a file (spec 016 §3.4, §4.2)."""
    from vacancy_aggregator.db.models import Application, ApplicationEvent
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.domain.cv_library import backfill
    from vacancy_aggregator.skills import SkillStore

    variant = await _setup(client)
    v2 = await _vacancy(db, "2", "Go")
    v3 = await _vacancy(db, "3", "Rust")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    for name, body in (
        ("a.pdf", b"sent"),
        ("a.tex", b"tex"),
        ("f1.pdf", b"same"),
        ("f2.pdf", b"same"),
    ):
        (uploads / name).write_bytes(body)

    def old(vacancy_id: int, path: str, **extra) -> Application:
        return Application(
            vacancy_id=vacancy_id,
            stage="applied",
            resume_name=f"{vacancy_id}.pdf",
            resume_type="application/pdf",
            resume_size=4,
            resume_path=path,
            **extra,
        )

    async with db.begin() as s:
        apps = [
            old(
                1,
                "a.pdf",
                cv_variant_id=variant["id"],
                resume_source_name="a.tex",
                resume_source_type="application/x-tex",
                resume_source_path="a.tex",
            ),
            old(v2, "f1.pdf"),
            old(v3, "f2.pdf"),
        ]
        s.add_all(apps)
        await s.flush()
        s.add_all(
            ApplicationEvent(application_id=a.id, kind="applied", to_value="applied") for a in apps
        )

    store = SkillStore(tmp_path / "skills.yaml")
    async with db.begin() as s:
        assert await backfill(s, ResumeStore(tmp_path), store.load()) == 3
    async with db.begin() as s:
        assert await backfill(s, ResumeStore(tmp_path), store.load()) == 0

    first = (await client.get("/api/vacancies/1/application")).json()
    snapshot = (await client.get(f"/api/cv/snapshots/{first['cv_snapshot']['id']}")).json()
    assert snapshot["variant"]["id"] == variant["id"] and snapshot["has_markdown"]
    pdf = await client.get(f"/api/cv/snapshots/{snapshot['id']}/pdf")
    assert pdf.content == b"sent"  # what was sent, not a rebuild
    a2 = (await client.get(f"/api/vacancies/{v2}/application")).json()
    a3 = (await client.get(f"/api/vacancies/{v3}/application")).json()
    assert a2["cv_file"]["id"] == a3["cv_file"]["id"]  # the same content
    # Cancelling one keeps the other application's file on disk.
    await client.delete(f"/api/vacancies/{v2}/application")
    assert (uploads / "f2.pdf").exists()


async def test_library_filters_and_views(client, db) -> None:  # noqa: F811
    root = await _setup(client)
    child = (
        await client.post(
            "/api/cv/variants", json={"name": "Под Go", "parent_id": root["id"], "vacancy_id": 1}
        )
    ).json()
    other = (
        await client.post(
            "/api/cv/variants",
            json={"name": "Middle EN", "overrides": {"lang": "en"}},
        )
    ).json()
    v2 = await _vacancy(db, "2", "Kotlin")
    await _apply(client, 1, cv_variant_id=child["id"])
    await _apply(client, v2, files={"resume": ("cv.pdf", b"%PDF file", "application/pdf")})
    await client.post(
        "/api/vacancies/1/application/outcome", json={"outcome": "offer", "comment": "ура"}
    )

    everything = await _library(client, view="list")
    kinds = sorted(i["kind"] for i in everything["items"])
    assert kinds == ["file", "snapshot", "variant", "variant", "variant"]
    child_row = next(i for i in everything["items"] if i["key"] == f"v:{child['id']}")
    assert child_row["snapshots_count"] == 1 and child_row["offer_count"] == 1

    offers = await _library(client, view="list", outcomes="offer")
    assert sorted(i["key"] for i in offers["items"]) == sorted([f"v:{child['id']}", "s:1"])
    # The tree shows the matching ones with their ancestors, dimmed.
    tree = await _library(client, outcomes="offer")
    assert [(i["key"], i["matched"]) for i in tree["items"]] == [
        (f"v:{root['id']}", False),
        (f"v:{child['id']}", True),
        ("s:1", True),
    ]
    assert tree["total"] == 1 and tree["matched"] == 2

    base = await _library(client, view="list", base_id=root["id"])
    assert sorted(i["kind"] for i in base["items"]) == ["snapshot", "variant", "variant"]
    en = await _library(client, view="list", langs="en")
    assert [i["name"] for i in en["items"]] == ["Middle EN"]
    found = await _library(client, view="list", q="kotlin")
    assert [i["kind"] for i in found["items"]] == ["file"]
    files_only = await _library(client, view="list", kinds=["file", "snapshot"], applied="true")
    assert sorted(i["kind"] for i in files_only["items"]) == ["file", "snapshot"]
    by_name = await _library(client, view="list", kinds="variant", sort="name", order="asc")
    assert [i["name"] for i in by_name["items"]] == ["Middle EN", "Senior", "Под Go"]
    tree_all = await _library(client)
    assert [i["kind"] for i in tree_all["items"] if i["parent_key"] is None] == [
        "variant",
        "variant",
        "file",
    ]
    assert other["id"]


async def test_copy_variant(client) -> None:  # noqa: F811
    root = await _setup(client)
    child = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "Под Go",
                "parent_id": root["id"],
                "overrides": {"title": {"ru": "Middle", "en": "Middle"}},
            },
        )
    ).json()
    copy = (await client.post(f"/api/cv/variants/{child['id']}/copy", json={})).json()
    assert copy["name"] == "Под Go (копия)" and copy["parent_id"] == root["id"]
    assert copy["own"] == child["own"]
    moved = (
        await client.post(
            f"/api/cv/variants/{child['id']}/copy",
            json={"name": "Сам по себе", "parent_id": None, "vacancy_id": 1},
        )
    ).json()
    assert moved["parent_id"] is None and moved["vacancy"]["id"] == 1
    assert (await client.post("/api/cv/variants/999/copy", json={})).status_code == 404


async def test_create_variant_heir(client) -> None:  # noqa: F811
    root = await _setup(client)
    child = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "Под Go",
                "parent_id": root["id"],
                "overrides": {"title": {"ru": "Middle", "en": "Middle"}},
            },
        )
    ).json()
    heir = (await client.post(f"/api/cv/variants/{child['id']}/children", json={})).json()
    assert heir["name"] == "Под Go — наследник"
    assert heir["parent_id"] == child["id"] and heir["own"] == {}
    assert heir["inherited"] == merge(child["inherited"], child["own"])

    # The heir sees the variant's edits: its own stay empty (spec 016 §7).
    edited = {"title": {"ru": "Senior", "en": "Senior"}}
    await client.patch(f"/api/cv/variants/{child['id']}", json={"overrides": edited})
    again = (await client.get(f"/api/cv/variants/{heir['id']}")).json()
    assert again["own"] == {} and again["inherited"]["title"] == edited["title"]

    named = (
        await client.post(
            f"/api/cv/variants/{child['id']}/children", json={"name": "Свой наследник"}
        )
    ).json()
    assert named["name"] == "Свой наследник"
    assert (await client.post("/api/cv/variants/999/children", json={})).status_code == 404


async def test_export_import_archive(client, db) -> None:  # noqa: F811
    variant = await _setup(client)
    await client.patch(f"/api/cv/variants/{variant['id']}", json={"note": "private"})
    await _apply(client, 1, cv_variant_id=variant["id"])
    await client.post(
        "/api/cv/files", files={"file": ("base.pdf", b"%PDF base", "application/pdf")}
    )
    plain = await client.get("/api/cv/export")
    assert "snapshots" not in plain.json()
    archive = await client.get("/api/cv/export", params={"files": "true"})
    assert archive.headers["content-type"] == "application/zip"

    # Into a library that lost its items: they come back, linked to the new variant ids.
    await client.delete("/api/cv/snapshots/1")
    await client.delete("/api/cv/files/1")
    r = await client.post(
        "/api/cv/import-archive", files={"archive": ("cv.zip", archive.content, "application/zip")}
    )
    assert r.status_code == 204, r.text
    listed = await _library(client, view="list")
    names = sorted((i["kind"], i["name"]) for i in listed["items"])
    assert names == [("file", "base"), ("snapshot", "Senior"), ("variant", "Senior")]
    snapshot = next(i for i in listed["items"] if i["kind"] == "snapshot")
    assert snapshot["note"] == "private"
    new_variant = next(i for i in listed["items"] if i["kind"] == "variant")
    assert new_variant["note"] == "private"
    assert snapshot["parent_key"] == new_variant["key"]
    pdf = await client.get(f"/api/cv/snapshots/{snapshot['id']}/pdf")
    assert pdf.content.startswith(b"%PDF")
    # Importing again adds nothing.
    await client.post(
        "/api/cv/import-archive", files={"archive": ("cv.zip", archive.content, "application/zip")}
    )
    assert len((await _library(client, view="list"))["items"]) == 3
    bad = await client.post("/api/cv/import-archive", files={"archive": ("x.zip", b"nope", "x")})
    assert bad.status_code == 422


async def _take(client, variant_id: int, name: str = "") -> dict:  # noqa: F811
    r = await client.post(f"/api/cv/variants/{variant_id}/snapshot", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def _snapshot(client, snapshot_id: int) -> dict:  # noqa: F811
    r = await client.get(f"/api/cv/snapshots/{snapshot_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_manual_snapshot(client, db) -> None:  # noqa: F811
    """Spec 016 §3.2, §3.3: «Сделать снимок» without an application, kept for good."""
    variant = await _setup(client)
    v2 = await _vacancy(db, "2", "Go")
    taken = await _take(client, variant["id"], "Senior — hh.ru")
    snapshot = taken["snapshot"]
    assert not taken["existing"] and snapshot["manual"]
    assert snapshot["name"] == "Senior — hh.ru" and snapshot["applications"] == []
    assert snapshot["variant"]["id"] == variant["id"] and snapshot["has_base"]
    # Unchanged: the same snapshot, its name kept.
    again = await _take(client, variant["id"], "другое")
    assert again["existing"] and again["snapshot"]["id"] == snapshot["id"]
    assert again["snapshot"]["name"] == "Senior — hh.ru"
    # An application reuses it; cancelling the application does not remove it.
    app = await _apply(client, 1, cv_variant_id=variant["id"])
    assert app["cv_snapshot"]["id"] == snapshot["id"]
    await client.delete("/api/vacancies/1/application")
    assert (await _snapshot(client, snapshot["id"]))["manual"]

    # A snapshot made by an application becomes manual and survives its cancelling.
    await client.patch(f"/api/cv/variants/{variant['id']}", json={"overrides": {"lang": "en"}})
    by_app = (await _apply(client, v2, cv_variant_id=variant["id"]))["cv_snapshot"]
    assert not (await _snapshot(client, by_app["id"]))["manual"]
    kept = await _take(client, variant["id"])
    assert kept["existing"] and kept["snapshot"]["id"] == by_app["id"]
    assert kept["snapshot"]["manual"]
    await client.delete(f"/api/vacancies/{v2}/application")
    assert (await _snapshot(client, by_app["id"]))["manual"]

    # An empty name — the variant's; an unknown variant — 404.
    await client.patch(f"/api/cv/variants/{variant['id']}", json={"overrides": {"lang": "ru"}})
    r = await client.post(f"/api/cv/variants/{variant['id']}/snapshot", json={})
    assert r.status_code == 201 and r.json()["existing"]  # the first one, still there
    await client.patch(
        f"/api/cv/variants/{variant['id']}",
        json={"overrides": {"title": {"ru": "Lead", "en": "Lead"}}},
    )
    fresh = await _take(client, variant["id"])
    assert not fresh["existing"] and fresh["snapshot"]["name"] == "Senior"
    assert (await client.post("/api/cv/variants/999/snapshot", json={})).status_code == 404


async def test_manual_snapshot_in_archive(client, db) -> None:  # noqa: F811
    variant = await _setup(client)
    snapshot = (await _take(client, variant["id"]))["snapshot"]
    archive = await client.get("/api/cv/export", params={"files": "true"})
    await client.delete(f"/api/cv/snapshots/{snapshot['id']}")
    r = await client.post(
        "/api/cv/import-archive", files={"archive": ("cv.zip", archive.content, "application/zip")}
    )
    assert r.status_code == 204, r.text
    [item] = (await _library(client, view="list", kinds="snapshot"))["items"]
    assert (await _snapshot(client, item["id"]))["manual"]


async def test_edits_badge(client) -> None:  # noqa: F811
    """Spec 009 §4.5: own edits only, the language is not an edit; the editor has the same."""
    root = await _setup(client)
    await client.patch(
        f"/api/cv/variants/{root['id']}", json={"overrides": {"lang": "ru", "about": {"ru": "О"}}}
    )
    child = (
        await client.post(
            "/api/cv/variants",
            json={
                "name": "Под Go",
                "parent_id": root["id"],
                "overrides": {"lang": "en", "title": {"ru": "Заголовок", "en": "Title"}},
            },
        )
    ).json()
    assert (child["edits"], child["edits_summary"]) == (1, ["заголовок"])
    rows = {i["name"]: i for i in (await _library(client, view="list"))["items"]}
    assert (rows["Senior"]["edits"], rows["Senior"]["edits_summary"]) == (1, ["о себе"])
    assert (rows["Под Go"]["edits"], rows["Под Go"]["edits_summary"]) == (1, ["заголовок"])


async def test_snapshot_second_language_needs_confirmation(client, db, tmp_path) -> None:  # noqa: F811
    """The second language fails: no snapshot until the user allows a one-language one (033)."""
    variant = await _setup(client)
    await _no_english(client)
    r = await client.post(f"/api/cv/variants/{variant['id']}/snapshot", json={"name": "One"})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "alt-unavailable" and detail["errors"]
    assert (await client.get("/api/cv/snapshots")).json() == []
    uploads = tmp_path / "uploads"
    assert not uploads.exists() or not list(uploads.iterdir())  # no files written

    r = await client.post(
        f"/api/cv/variants/{variant['id']}/snapshot",
        json={"name": "One", "allow_single_language": True},
    )
    assert r.status_code == 201, r.text
    snapshot = r.json()["snapshot"]
    assert snapshot["lang"] == "ru" and snapshot["alternates"] == []
    assert (await client.get(f"/api/cv/snapshots/{snapshot['id']}/pdf?lang=en")).status_code == 404


async def test_application_second_language_needs_confirmation(client, db, tmp_path) -> None:  # noqa: F811
    """An application with a failed second language is refused until confirmed (033 §6.3)."""
    variant = await _setup(client)
    await _no_english(client)
    vacancy = await _vacancy(db, "9", "Go")
    r = await client.post(
        f"/api/vacancies/{vacancy}/application", data={"cv_variant_id": str(variant["id"])}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "alt-unavailable"
    assert (await client.get(f"/api/vacancies/{vacancy}/application")).status_code == 404

    r = await client.post(
        f"/api/vacancies/{vacancy}/application",
        data={"cv_variant_id": str(variant["id"]), "allow_single_language": "true"},
    )
    assert r.status_code == 201, r.text
    snapshot = (await client.get(f"/api/cv/snapshots/{r.json()['cv_snapshot']['id']}")).json()
    assert snapshot["alternates"] == []


async def test_backfill_alt(client, db, tmp_path) -> None:  # noqa: F811
    """An old snapshot gets its second language from its stored base (spec 033 §8)."""
    from vacancy_aggregator.db.models import CvSnapshot
    from vacancy_aggregator.domain import cv_library as library
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.skills.registry import parse_registry

    registry = parse_registry({"skills": []})
    resumes = ResumeStore(tmp_path)
    variant = await _setup(client)
    taken = await client.post(f"/api/cv/variants/{variant['id']}/snapshot", json={"name": "Old"})
    snapshot_id = taken.json()["snapshot"]["id"]

    async with db.begin() as s:
        snapshot = await s.get(CvSnapshot, snapshot_id)
        assert snapshot is not None
        snapshot.alt = None  # as if made before spec 033
        await s.flush()
        dry = await library.backfill_alt(s, resumes, snapshot, registry, write=False)
        assert dry.built and dry.error is None and dry.written == []
        assert snapshot.alt is None  # a dry run writes nothing
        result = await library.backfill_alt(s, resumes, snapshot, registry)
        assert result.built and result.error is None and len(result.written) == 2
        alt = snapshot.alt or {}
        assert alt.get("lang") == "en" and alt.get("markdown")

    after = (await client.get(f"/api/cv/snapshots/{snapshot_id}")).json()
    assert [a["lang"] for a in after["alternates"]] == ["en"]
    en = (await client.get(f"/api/cv/snapshots/{snapshot_id}/markdown?lang=en")).text
    assert "Ivan Petrov" in en

    # A snapshot without a base cannot be built: it is skipped, not changed.
    async with db.begin() as s:
        snapshot = await s.get(CvSnapshot, snapshot_id)
        assert snapshot is not None
        snapshot.alt = None
        snapshot.overrides = None
        await s.flush()
        missing = await library.backfill_alt(s, resumes, snapshot, registry)
        assert not missing.built and "основы" in (missing.error or "")
        assert snapshot.alt is None


async def test_cv_purpose(client, monkeypatch) -> None:  # noqa: F811
    from vacancy_aggregator.specializations import SpecializationStore
    from vacancy_aggregator.specializations.registry import parse_specializations

    names = ["Backend", "QA"]
    monkeypatch.setattr(
        SpecializationStore,
        "load",
        lambda _: parse_specializations(
            {"specializations": [{"name": n, "synonyms": []} for n in names]}
        ),
    )
    variant = await _setup(client)
    path = f"/api/cv/variants/{variant['id']}"
    assert variant["note"] == "" and variant["specializations"] == []
    purpose = {"note": 'Only "API"\nsecond line', "specializations": ["QA", "Backend"]}
    assert (await client.patch(path, json=purpose)).status_code == 200
    for suffix in ("copy", "children"):
        copy = (await client.post(f"{path}/{suffix}", json={})).json()
        assert copy["note"] == purpose["note"] and copy["specializations"] == names[::-1]
    snap = (await _take(client, variant["id"]))["snapshot"]
    doc = (
        await client.post(
            "/api/cv/documents", json={"origin": "variant", "source_id": variant["id"]}
        )
    ).json()
    assert purpose["note"] not in doc["body"]
    file = (
        await client.post(
            "/api/cv/files", files={"file": ("base.pdf", b"%PDF base", "application/pdf")}
        )
    ).json()
    await client.patch(f"/api/cv/files/{file['id']}", json=purpose)
    assert all(purpose.items() <= row.items() for row in (await _library(client))["items"])
    names.remove("QA")
    for kind, item in [
        ("variants", variant),
        ("snapshots", snap),
        ("documents", doc),
        ("files", file),
    ]:
        url = f"/api/cv/{kind}/{item['id']}"
        for bad in [["Backend", "Backend"], ["unknown"], "Backend", None]:
            response = await client.patch(url, json={"note": "lost", "specializations": bad})
            assert response.status_code == 422
        assert purpose.items() <= (await client.get(url)).json().items()
        result = (await client.patch(url, json={"note": "  "})).json()
        assert not result["note"] and result["specializations"] == purpose["specializations"]
        assert (await client.patch(url, json={"specializations": []})).json()[
            "specializations"
        ] == []
        assert (await client.patch(url, json=purpose)).status_code == 422
        assert (await client.patch(f"/api/cv/{kind}/999999", json=purpose)).status_code == 404
