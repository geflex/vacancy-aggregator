"""TeX documents: hand-edited LaTeX resumes in the library (spec 020)."""

import pytest
from test_cv_db import PROFILE, SKILLS, client  # noqa: F401 — the fixture
from test_cv_library_db import _apply, _library, _vacancy

from vacancy_aggregator.cv import latex

pytestmark = pytest.mark.db

assert SKILLS

BROKEN = "\\documentclass{article}\n\\begin{document}\n\\oops\n\\end{document}\n"


@pytest.fixture(autouse=True)
def fake_latex(monkeypatch):
    async def build(source: str, timeout_s: float = 0) -> bytes:
        if "\\oops" in source:
            line = source.splitlines().index("\\oops") + 1
            log = f"! Undefined control sequence.\nl.{line} \\oops\n"
            raise latex.LatexError("ошибка сборки LaTeX", log)
        return b"%PDF-1.5\n" + source.encode()[-200:]

    monkeypatch.setattr(latex, "build", build)


async def _variant(client) -> dict:  # noqa: F811
    r = await client.put("/api/cv/profile", json={"document": PROFILE})
    assert r.status_code == 200, r.text
    r = await client.post("/api/cv/variants", json={"name": "Senior", "overrides": {"lang": "ru"}})
    return r.json()


async def _scores(client, variant_id: int, document_id: int) -> tuple:  # noqa: F811
    matches = (await client.get("/api/vacancies/1/cv-matches")).json()
    variant = next(m for m in matches["variants"] if m["variant_id"] == variant_id)
    document = next(m for m in matches["documents"] if m["document_id"] == document_id)
    return (variant["match"] or {}).get("score"), (document["match"] or {}).get("score")


async def _create(client, **body) -> dict:  # noqa: F811
    r = await client.post("/api/cv/documents", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_from_variant(client) -> None:  # noqa: F811
    variant = await _variant(client)
    source = (await client.get(f"/api/cv/variants/{variant['id']}/source")).text
    doc = await _create(client, origin="variant", source_id=variant["id"], vacancy_id=1)
    assert doc["name"] == "Senior (TeX)" and doc["body"] == source
    assert doc["source_variant"]["id"] == variant["id"] and doc["vacancy"]["id"] == 1
    assert (doc["lang"], doc["level"], doc["build_ok"]) == ("ru", "senior", True)
    assert doc["skills"] == {"FastAPI": 2.0, "PostgreSQL": 2.0}

    # The profile changes, the document does not (§1 non-goals).
    edited = {**PROFILE, "name": {"ru": "Пётр Иванов", "en": None}}
    r = await client.put("/api/cv/profile", json={"document": edited})
    assert r.status_code == 200, r.text
    again = (await client.get(f"/api/cv/documents/{doc['id']}")).json()
    assert again["body"] == source

    # The match is by the document's skills (§5.1): the same as the variant's until edited.
    by_variant, by_document = await _scores(client, variant["id"], doc["id"])
    assert by_document == by_variant is not None
    skills = {"Kafka": 1, "PostgreSQL": 2}
    r = await client.patch(f"/api/cv/documents/{doc['id']}", json={"skills": skills})
    assert r.json()["skills"] == {"Kafka": 1.0, "PostgreSQL": 2.0}
    _, edited_score = await _scores(client, variant["id"], doc["id"])
    assert (by_variant, edited_score) == (33, 67)
    # The feed ranks by a document too.
    r = await client.get("/api/vacancies", params={"rank_document": doc["id"]})
    assert r.status_code == 200 and r.json()["items"][0]["match"]["score"] == edited_score

    # Deleting the base keeps the document.
    assert (await client.delete(f"/api/cv/variants/{variant['id']}")).status_code == 204
    after = (await client.get(f"/api/cv/documents/{doc['id']}")).json()
    assert after["source_variant"] is None and after["body"] == source


async def test_build_errors_and_versions(client) -> None:  # noqa: F811
    doc = await _create(client, origin="empty")
    assert doc["name"] == "TeX-документ" and doc["build_ok"] is True
    r = await client.post("/api/cv/documents/preview", json={"body": BROKEN})
    assert r.status_code == 422 and "строка 3" in r.json()["detail"]["message"]
    assert "l.3" in r.json()["detail"]["errors"][0]

    r = await client.put(f"/api/cv/documents/{doc['id']}", json={"body": BROKEN, "version": 1})
    saved = r.json()
    assert (saved["build_ok"], saved["version"]) == (False, 2)
    assert "строка 3" in saved["build_error"]
    stale = await client.put(f"/api/cv/documents/{doc['id']}", json={"body": "x", "version": 1})
    assert stale.status_code == 409
    # A document that does not build cannot be sent, and the filter finds it.
    r = await client.post("/api/vacancies/1/application", data={"cv_document_id": str(doc["id"])})
    assert r.status_code == 422
    found = await _library(client, build_errors="true", view="list")
    assert [i["key"] for i in found["items"]] == [f"d:{doc['id']}"]


async def test_apply_with_document(client, db) -> None:  # noqa: F811
    variant = await _variant(client)
    doc = await _create(client, origin="variant", source_id=variant["id"])
    v2 = await _vacancy(db, "2", "Go")
    v3 = await _vacancy(db, "3", "Rust")

    first = await _apply(client, 1, cv_document_id=doc["id"])
    snapshot_id = first["cv_snapshot"]["id"]
    assert first["cv_document"]["id"] == doc["id"] and first["cv_variant"] is None
    snapshot = (await client.get(f"/api/cv/snapshots/{snapshot_id}")).json()
    assert snapshot["document"]["id"] == doc["id"] and snapshot["has_base"] is False
    assert snapshot["has_markdown"] is False and snapshot["source_name"] == "Senior (TeX).tex"
    source = (await client.get(f"/api/cv/snapshots/{snapshot_id}/source")).text
    assert source == doc["body"]

    # The same text — the same snapshot; edited — a new one; the old one does not change.
    again = await _apply(client, v2, cv_document_id=doc["id"])
    assert again["cv_snapshot"]["id"] == snapshot_id
    body = doc["body"].replace("\\end{document}", "Ещё строка\n\\end{document}")
    await client.put(f"/api/cv/documents/{doc['id']}", json={"body": body, "version": 1})
    third = await _apply(client, v3, cv_document_id=doc["id"])
    assert third["cv_snapshot"]["id"] != snapshot_id
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}/source")).text == source

    shown = (await client.get(f"/api/cv/documents/{doc['id']}")).json()
    assert {a["vacancy_id"] for a in shown["applications"]} == {1, v2, v3}
    assert len(shown["snapshots"]) == 2

    # No profile base: no copy or child-variant (§6), but «Править как TeX» works.
    r = await client.post(f"/api/cv/snapshots/{snapshot_id}/copy", json={"name": "x"})
    assert r.status_code == 409
    from_snapshot = await _create(client, origin="snapshot", source_id=snapshot_id)
    assert from_snapshot["body"] == source and from_snapshot["skills"] == doc["skills"]

    # Deleting the document keeps its snapshots.
    assert (await client.delete(f"/api/cv/documents/{doc['id']}")).status_code == 204
    kept = (await client.get(f"/api/cv/snapshots/{snapshot_id}")).json()
    assert kept["document"] is None and len(kept["applications"]) == 2


async def test_upload_and_copy(client) -> None:  # noqa: F811
    tex = "\\documentclass{article}\n\\begin{document}\nПривет\n\\end{document}\n"
    r = await client.post(
        "/api/cv/documents/upload", files={"file": ("my cv.tex", tex.encode(), "text/x-tex")}
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert (doc["name"], doc["body"], doc["skills"]) == ("my cv", tex, {})
    assert doc["source_variant"] is None and doc["source_snapshot"] is None
    bad = await client.post(
        "/api/cv/documents/upload", files={"file": ("cv.tex", "Привет".encode("cp1251"))}
    )
    assert bad.status_code == 422
    pdf = await client.post(
        "/api/cv/documents/upload", files={"file": ("cv.pdf", b"%PDF", "application/pdf")}
    )
    assert pdf.status_code == 422

    copy = await _create(client, origin="document", source_id=doc["id"], vacancy_id=1)
    assert copy["name"] == "my cv (копия)" and copy["body"] == tex and copy["vacancy"]["id"] == 1


async def test_apply_with_tex_file(client, db) -> None:  # noqa: F811
    # A `.tex` in the «Файл» mode: a document for the vacancy, sent as one (§6).
    broken = await client.post(
        "/api/vacancies/1/application", files={"resume": ("bad.tex", BROKEN.encode())}
    )
    assert broken.status_code == 422
    assert (await client.get("/api/cv/documents")).json() == []

    tex = "\\documentclass{article}\n\\begin{document}\nПривет\n\\end{document}\n"
    r = await client.post(
        "/api/vacancies/1/application",
        files={"resume": ("my cv.tex", tex.encode(), "text/x-tex")},
        data={"cover_letter": ""},
    )
    assert r.status_code == 201, r.text
    app = r.json()
    docs = (await client.get("/api/cv/documents")).json()
    assert [(d["name"], d["vacancy"]["id"]) for d in docs] == [("my cv", 1)]
    assert app["cv_document"]["id"] == docs[0]["id"] and app["cv_file"] is None
    snapshot_id = app["cv_snapshot"]["id"]
    assert (await client.get(f"/api/cv/snapshots/{snapshot_id}/source")).text == tex


async def test_rename_skill(client, db) -> None:  # noqa: F811
    from vacancy_aggregator.domain import cv as cv_domain

    doc = await _create(client, origin="empty")
    await client.patch(
        f"/api/cv/documents/{doc['id']}",
        json={"skills": {"postgres": 3, "FastAPI": 0, "Cursor": None}},
    )
    shown = (await client.get(f"/api/cv/documents/{doc['id']}")).json()
    # Registry names; `None` — without years (spec 018 §3.6).
    assert shown["skills"] == {"PostgreSQL": 3.0, "FastAPI": 0.0, "Cursor": None}
    async with db.begin() as s:
        await cv_domain.rename_skill(s, "FastAPI", "Fast API")
    shown = (await client.get(f"/api/cv/documents/{doc['id']}")).json()
    assert shown["skills"] == {"PostgreSQL": 3.0, "Fast API": 0.0, "Cursor": None}
    r = await client.patch(f"/api/cv/documents/{doc['id']}", json={"skills": {"Go": -1}})
    assert r.status_code == 422


async def test_library_tree(client, db) -> None:  # noqa: F811
    variant = await _variant(client)
    doc = await _create(client, origin="variant", source_id=variant["id"], vacancy_id=1)
    loose = await _create(client, origin="empty", name="Свой")
    app = await _apply(client, 1, cv_document_id=doc["id"])
    snapshot_key = f"s:{app['cv_snapshot']['id']}"

    tree = await _library(client)
    keys = [i["key"] for i in tree["items"]]
    by_key = {i["key"]: i for i in tree["items"]}
    v, d, d2 = f"v:{variant['id']}", f"d:{doc['id']}", f"d:{loose['id']}"
    assert keys == [v, d, snapshot_key, d2]  # variants, then documents without a base
    assert by_key[d]["parent_key"] == v and by_key[d]["base"] == "Senior"
    assert by_key[snapshot_key]["parent_key"] == d and by_key[d]["snapshots_count"] == 1
    assert by_key[d]["applications_count"] == 1 and by_key[d]["vacancy"]["id"] == 1
    assert by_key[d2]["parent_key"] is None

    only = await _library(client, kinds="document", view="list")
    assert {i["key"] for i in only["items"]} == {d, d2}
    # «Основа: вариант» — its documents and their snapshots too.
    base = await _library(client, base_id=variant["id"], view="list")
    assert {i["key"] for i in base["items"]} == {v, d, snapshot_key}
    found = await _library(client, q="свой", view="list")
    assert [i["key"] for i in found["items"]] == [d2]


async def test_export_import(client, db) -> None:  # noqa: F811
    variant = await _variant(client)
    doc = await _create(client, origin="variant", source_id=variant["id"])
    await client.patch(f"/api/cv/documents/{doc['id']}", json={"note": "заметка"})
    app = await _apply(client, 1, cv_document_id=doc["id"])
    from_snapshot = await _create(
        client, origin="snapshot", source_id=app["cv_snapshot"]["id"], name="Из снимка"
    )
    assert from_snapshot["source_snapshot"]["id"] == app["cv_snapshot"]["id"]
    archive = await client.get("/api/cv/export", params={"files": "true"})
    plain = (await client.get("/api/cv/export")).json()
    assert [d["name"] for d in plain["documents"]] == ["Senior (TeX)", "Из снимка"]

    for _ in range(2):  # the second import changes nothing
        r = await client.post(
            "/api/cv/import-archive",
            files={"archive": ("cv.zip", archive.content, "application/zip")},
        )
        assert r.status_code == 204, r.text
        listed = (await _library(client, view="list", kinds="document"))["items"]
        assert sorted(i["name"] for i in listed) == ["Senior (TeX)", "Из снимка"]
        new_doc = next(i for i in listed if i["name"] == "Senior (TeX)")
        shown = (await client.get(f"/api/cv/documents/{new_doc['id']}")).json()
        assert shown["body"] == doc["body"] and shown["note"] == "заметка"
        assert shown["skills"] == doc["skills"] and shown["source_variant"]["name"] == "Senior"
        assert len(shown["snapshots"]) == 1
        copy = next(i for i in listed if i["name"] == "Из снимка")
        copy_shown = (await client.get(f"/api/cv/documents/{copy['id']}")).json()
        assert copy_shown["source_snapshot"]["id"] == shown["snapshots"][0]["id"]

    # A JSON export made before spec 020 (no «documents») keeps the documents.
    del plain["documents"]
    assert (await client.post("/api/cv/import", json=plain)).status_code == 204
    assert len((await _library(client, view="list", kinds="document"))["items"]) == 2


async def test_manual_document_snapshot(client) -> None:  # noqa: F811
    """Spec 016 §3.2: «Сделать снимок» of a TeX document."""
    doc = await _create(client, origin="empty", name="Моё")
    r = await client.post(f"/api/cv/documents/{doc['id']}/snapshot", json={"name": ""})
    assert r.status_code == 201, r.text
    taken = r.json()
    assert not taken["existing"] and taken["snapshot"]["manual"]
    assert taken["snapshot"]["name"] == "Моё" and taken["snapshot"]["document"]["id"] == doc["id"]
    again = (await client.post(f"/api/cv/documents/{doc['id']}/snapshot", json={})).json()
    assert again["existing"] and again["snapshot"]["id"] == taken["snapshot"]["id"]
    assert (await client.post("/api/cv/documents/999/snapshot", json={})).status_code == 404
