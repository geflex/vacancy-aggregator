"""Export and import of the library with its files (spec 016 §10)."""

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import (
    CvDocument,
    CvFile,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.applications import ResumeStore, StoredFile
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.cv.purpose import archived_specializations

from .common import note_with_level, sha256_of
from .snapshots import alt_paths

# --- export / import with files (spec 016 §10) ---------------------------------------------------

_ARCHIVE_JSON = "cv.json"


def _archived(path: str | None) -> str | None:
    return f"files/{path}" if path else None


def _archived_alt(alt: dict[str, Any] | None) -> dict[str, Any] | None:
    """A snapshot's second language for the archive: its files under `files/` (spec 033 §4.3)."""
    if not alt:
        return None
    return {
        "lang": alt.get("lang"),
        "pdf_name": alt.get("pdf_name"),
        "pdf": _archived(alt.get("pdf_path")),
        "pdf_size": alt.get("pdf_size"),
        "source_name": alt.get("source_name"),
        "source_type": alt.get("source_type"),
        "source": _archived(alt.get("source_path")),
        "markdown": alt.get("markdown"),
        "text": alt.get("plain_text"),
    }


async def export_archive(session: AsyncSession, resumes: ResumeStore) -> bytes:
    data = await cv_domain.export_all(session)
    snapshots = list(await session.scalars(select(CvSnapshot).order_by(CvSnapshot.id)))
    files = list(await session.scalars(select(CvFile).order_by(CvFile.id)))
    data["snapshots"] = [
        {
            "id": s.id,
            "name": s.name,
            "specializations": s.specializations,
            "note": s.note,
            "cv_variant_id": s.cv_variant_id,
            "document_id": s.document_id,
            "lang": s.lang,
            "content_hash": s.content_hash,
            "pdf_name": s.pdf_name,
            "pdf": _archived(s.pdf_path),
            "source_name": s.source_name,
            "source_type": s.source_type,
            "source": _archived(s.source_path),
            "markdown": s.markdown,
            "text": s.plain_text,
            "alt": _archived_alt(s.alt),
            "resolved": s.resolved,
            "experience": s.experience,
            "errors": s.errors,
            "warnings": s.warnings,
            "overrides": s.overrides,
            "profile_version_id": s.profile_version_id,
            "origin": s.origin,
            "created_at": s.created_at.isoformat(),
        }
        for s in snapshots
    ]
    exported = {v["id"] for v in data["profile_versions"]}
    wanted = {s.profile_version_id for s in snapshots if s.profile_version_id} - exported
    if wanted:
        for version in await session.scalars(
            select(CvProfileVersion).where(CvProfileVersion.id.in_(wanted))
        ):
            data["profile_versions"].append(cv_domain.version_out(version))
    data["files"] = [
        {
            "id": f.id,
            "name": f.name,
            "specializations": f.specializations,
            "filename": f.filename,
            "content_type": f.content_type,
            "sha256": f.sha256,
            "lang": f.lang,
            "note": f.note,
            "origin": f.origin,
            "file": _archived(f.path),
            "created_at": f.created_at.isoformat(),
        }
        for f in files
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_ARCHIVE_JSON, json.dumps(data, ensure_ascii=False, indent=2))
        written: set[str] = set()
        paths = [p for s in snapshots for p in (s.pdf_path, s.source_path, *alt_paths(s)) if p]
        for path in [*paths, *(f.path for f in files)]:
            local = resumes.path(path)
            if path not in written and local.is_file():
                archive.write(local, f"files/{path}")
                written.add(path)
    return buffer.getvalue()


async def import_archive(session: AsyncSession, resumes: ResumeStore, content: bytes) -> list[str]:
    """Profile, variants, templates are replaced; snapshots and files are added unless already
    here. Returns the paths written (to remove if the transaction fails)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        data = json.loads(archive.read(_ARCHIVE_JSON))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise CvError(422, f"импорт: это не архив резюме ({exc})") from exc
    names = set(archive.namelist())

    def read(member: Any) -> bytes | None:
        return archive.read(member) if isinstance(member, str) and member in names else None

    imported = await cv_domain.import_all(session, data)
    new_ids = imported.variants
    written: list[str] = []
    snapshot_ids: dict[Any, int] = {}

    def moved_templates(overrides: Any) -> Any:
        if not isinstance(overrides, dict):
            return None
        layout = overrides.get("layout") or {}
        moved = {k: imported.templates[v] for k, v in layout.items() if v in imported.templates}
        return {**overrides, "layout": {**layout, **moved}} if moved else overrides

    async def save(name: str, content_type: str, body: bytes) -> StoredFile:
        stored = await resumes.save_bytes(name, content_type, body)
        written.append(stored.path)
        return stored

    hashes: dict[str, int] = {
        h: sid
        for h, sid in await session.execute(
            select(CvSnapshot.content_hash, CvSnapshot.id).where(
                CvSnapshot.content_hash.is_not(None)
            )
        )
        if h is not None
    }
    for s in data.get("snapshots") or []:
        pdf = read(s.get("pdf"))
        if s.get("content_hash") and s["content_hash"] in hashes:
            snapshot_ids[s.get("id")] = hashes[s["content_hash"]]
            existing = await session.get(CvSnapshot, hashes[s["content_hash"]])
            document_id = imported.documents.get(s.get("document_id"))
            # Documents were replaced: link the one it came from.
            if document_id is not None and existing is not None and existing.cv_variant_id is None:
                existing.document_id = document_id
            if existing is not None and s.get("origin") == "manual":  # kept there — kept here
                existing.origin = "manual"
            continue
        if pdf is None:
            continue
        stored_pdf = await save(s.get("pdf_name") or "resume.pdf", "application/pdf", pdf)
        source_body = read(s.get("source"))
        source = (
            await save(
                s.get("source_name") or "source", s.get("source_type") or "text/plain", source_body
            )
            if source_body is not None and s.get("source_name")
            else None
        )
        alt_data = s.get("alt") or {}
        alt_body = read(alt_data.get("pdf")) if alt_data else None
        alt: dict[str, Any] | None = None
        if alt_body is not None:
            alt_pdf = await save(
                alt_data.get("pdf_name") or "resume.pdf", "application/pdf", alt_body
            )
            alt_source_body = read(alt_data.get("source"))
            alt_source = (
                await save(
                    alt_data.get("source_name") or "source",
                    alt_data.get("source_type") or "text/plain",
                    alt_source_body,
                )
                if alt_source_body is not None and alt_data.get("source_name")
                else None
            )
            alt = {
                "lang": alt_data.get("lang"),
                "pdf_name": alt_pdf.name,
                "pdf_path": alt_pdf.path,
                "pdf_size": alt_pdf.size,
                "source_name": alt_source.name if alt_source else None,
                "source_type": alt_source.content_type if alt_source else None,
                "source_path": alt_source.path if alt_source else None,
                "markdown": alt_data.get("markdown"),
                "plain_text": alt_data.get("text"),
            }
        created = CvSnapshot(
            specializations=archived_specializations(s),
            note=str(s.get("note") or ""),
            name=str(s.get("name") or stored_pdf.name),
            cv_variant_id=new_ids.get(s.get("cv_variant_id")),
            document_id=imported.documents.get(s.get("document_id")),
            lang=s.get("lang"),
            content_hash=s.get("content_hash"),
            pdf_name=stored_pdf.name,
            pdf_path=stored_pdf.path,
            pdf_size=stored_pdf.size,
            source_name=source.name if source else None,
            source_type=source.content_type if source else None,
            source_path=source.path if source else None,
            markdown=s.get("markdown"),
            plain_text=s.get("text"),
            alt=alt,
            resolved=s.get("resolved"),
            experience=s.get("experience"),
            errors=int(s.get("errors") or 0),
            warnings=int(s.get("warnings") or 0),
            overrides=moved_templates(s.get("overrides")),
            profile_version_id=imported.versions.get(s.get("profile_version_id")),
            origin="manual" if s.get("origin") == "manual" else "application",
            created_at=_when(s.get("created_at")),
        )
        session.add(created)
        await session.flush()
        snapshot_ids[s.get("id")] = created.id
        if s.get("content_hash"):
            hashes[s["content_hash"]] = created.id
    # Documents made from a snapshot get it back (spec 020 §8).
    for document_id, old_snapshot in imported.document_snapshots.items():
        if old_snapshot in snapshot_ids:
            document = await session.get(CvDocument, document_id)
            if document is not None:
                document.source_snapshot_id = snapshot_ids[old_snapshot]
    # Snapshot children flattened by the JSON part get their snapshot back (spec 017 §8).
    for variant_id, (old_snapshot, own) in imported.flattened.items():
        if old_snapshot in snapshot_ids:
            variant = await session.get(CvVariant, variant_id)
            if variant is not None:
                variant.parent_snapshot_id = snapshot_ids[old_snapshot]
                variant.overrides = own
    shas = set(await session.scalars(select(CvFile.sha256)))
    for f in data.get("files") or []:
        body = read(f.get("file"))
        if body is None:
            continue
        digest = sha256_of(body)
        if digest in shas:
            continue
        stored = await save(f.get("filename") or "resume", f.get("content_type") or "", body)
        session.add(
            CvFile(
                specializations=archived_specializations(f),
                name=str(f.get("name") or Path(stored.name).stem),
                filename=stored.name,
                content_type=f.get("content_type") or "application/octet-stream",
                size=stored.size,
                path=stored.path,
                sha256=digest,
                lang=f.get("lang") if f.get("lang") in ("ru", "en") else None,
                note=note_with_level(str(f.get("note") or ""), f.get("level")) or "",
                origin=f.get("origin")
                if f.get("origin") in ("application", "upload")
                else "upload",
                created_at=_when(f.get("created_at")),
            )
        )
        shas.add(digest)
    await session.flush()
    return written


def _when(value: Any) -> Any:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else func.now()
    except ValueError:
        return func.now()
