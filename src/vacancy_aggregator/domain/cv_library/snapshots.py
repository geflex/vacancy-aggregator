"""Snapshots of resumes (spec 016 §3) and releasing what no one uses any more (§10)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from vacancy_aggregator.cv.match import Match, match, variant_experience
from vacancy_aggregator.cv.model import merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import (
    Application,
    CvDocument,
    CvFile,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import cv_documents
from vacancy_aggregator.domain.applications import Released, ResumeStore, StoredFile
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.llm.resume import ResumeFileError, pdf_text
from vacancy_aggregator.skills.registry import Registry

from .common import sha256_of

# --- snapshots (spec 016 §3) ---------------------------------------------------------------------


async def _text(
    session: AsyncSession, variant: CvVariant, registry: Registry, output: Any
) -> str | None:
    try:
        return await cv_domain.build_text(session, variant, registry, output)
    except CvError:  # a broken Markdown/TXT template does not stop the application
        return None


async def snapshot_of(
    session: AsyncSession, resumes: ResumeStore, variant: CvVariant, registry: Registry
) -> tuple[CvSnapshot, list[str]]:
    """The variant's snapshot for an application: an existing one with the same content, or a
    new one. Returns it and the paths of files written for it (to remove if the application
    fails)."""
    built = await cv_domain.build(session, variant, registry)  # resolution errors refuse it
    markdown = await _text(session, variant, registry, "markdown")
    text = await _text(session, variant, registry, "text")
    content_hash = sha256_of("\0".join([built.source, markdown or "", text or ""]).encode())
    existing = await session.scalar(
        select(CvSnapshot)
        .where(CvSnapshot.cv_variant_id == variant.id, CvSnapshot.content_hash == content_hash)
        .order_by(CvSnapshot.id)
        .limit(1)
    )
    base = await cv_domain.Bases(session).of(variant)
    version = base.version or await cv_domain.ensure_version(session)
    if existing is not None:
        if existing.overrides is None:  # made before spec 017: the same output, now with a base
            existing.overrides = base.merged
            existing.profile_version_id = version.id
            await session.flush()
        return existing, []
    profile = base.profile
    resolution = resolve(profile, base.merged, registry, date.today())
    pdf = await resumes.save_bytes(built.pdf_name, "application/pdf", built.pdf)
    source = await resumes.save_bytes(built.source_name, built.source_type, built.source.encode())
    snapshot = CvSnapshot(
        name=variant.name,
        cv_variant_id=variant.id,
        lang=resolution.cv.lang,
        level=resolution.cv.level,
        content_hash=content_hash,
        pdf_name=pdf.name,
        pdf_path=pdf.path,
        pdf_size=pdf.size,
        source_name=source.name,
        source_type=source.content_type,
        source_path=source.path,
        markdown=markdown,
        plain_text=text,
        resolved=resolution.model_dump(mode="json", exclude={"elements"}),
        experience=variant_experience(profile, resolution, registry, date.today()),
        errors=len(resolution.errors),
        warnings=len(resolution.issues) - len(resolution.errors),
        overrides=base.merged,
        profile_version_id=version.id,
    )
    session.add(snapshot)
    await session.flush()
    return snapshot, [pdf.path, source.path]


async def snapshot_of_document(
    session: AsyncSession, resumes: ResumeStore, document: CvDocument, registry: Registry
) -> tuple[CvSnapshot, list[str]]:
    """A TeX document's snapshot for an application (spec 020 §6): the same text as an earlier
    snapshot of it — that one. Its TXT is the text of the PDF (for a cover letter, §5.2)."""
    content_hash = sha256_of(document.body.encode())
    existing = await session.scalar(
        select(CvSnapshot)
        .where(CvSnapshot.document_id == document.id, CvSnapshot.content_hash == content_hash)
        .order_by(CvSnapshot.id)
        .limit(1)
    )
    if existing is not None:
        return existing, []
    pdf_bytes, _ = await cv_documents.build(document.body)  # a LaTeX error refuses it
    try:
        text = pdf_text(pdf_bytes)
    except ResumeFileError:
        text = None
    pdf = await resumes.save_bytes(cv_documents.pdf_name(document), "application/pdf", pdf_bytes)
    source = await resumes.save_bytes(
        cv_documents.source_name(document), cv_documents.SOURCE_TYPE, document.body.encode()
    )
    snapshot = CvSnapshot(
        name=document.name,
        document_id=document.id,
        lang=document.lang,
        level=document.level,
        content_hash=content_hash,
        pdf_name=pdf.name,
        pdf_path=pdf.path,
        pdf_size=pdf.size,
        source_name=source.name,
        source_type=source.content_type,
        source_path=source.path,
        plain_text=text,
        experience=cv_documents.experience(document, registry),
    )
    session.add(snapshot)
    await session.flush()
    return snapshot, [pdf.path, source.path]


@dataclass
class ManualSnapshot:
    """A snapshot taken by hand (spec 016 §3.2); `existing` — one with the same content was
    already there and is now kept."""

    snapshot: CvSnapshot
    existing: bool


def _keep(snapshot: CvSnapshot, written: list[str], name: str) -> ManualSnapshot:
    existing = not written
    if not existing and name.strip():
        snapshot.name = name.strip()
    if snapshot.origin != "manual":
        snapshot.origin = "manual"
        snapshot.updated_at = func.now()
    return ManualSnapshot(snapshot, existing)


async def take_snapshot(
    session: AsyncSession, resumes: ResumeStore, variant: CvVariant, registry: Registry, name: str
) -> ManualSnapshot:
    """«Сделать снимок» of a variant: the same as an application makes, kept for good."""
    snapshot, written = await snapshot_of(session, resumes, variant, registry)
    result = _keep(snapshot, written, name)
    await session.flush()
    await session.refresh(snapshot)
    return result


async def take_document_snapshot(
    session: AsyncSession, resumes: ResumeStore, document: CvDocument, registry: Registry, name: str
) -> ManualSnapshot:
    """«Сделать снимок» of a TeX document (spec 020 §6)."""
    snapshot, written = await snapshot_of_document(session, resumes, document, registry)
    result = _keep(snapshot, written, name)
    await session.flush()
    await session.refresh(snapshot)
    return result


def snapshot_files(snapshot: CvSnapshot) -> tuple[StoredFile, StoredFile | None]:
    """The snapshot's PDF and source as an application stores them."""
    pdf = StoredFile(snapshot.pdf_name, "application/pdf", snapshot.pdf_size, snapshot.pdf_path)
    source = None
    if snapshot.source_path and snapshot.source_name:
        source = StoredFile(
            snapshot.source_name, snapshot.source_type or "text/plain", 0, snapshot.source_path
        )
    return pdf, source


async def get_snapshot(session: AsyncSession, snapshot_id: int) -> CvSnapshot:
    snapshot = await session.get(CvSnapshot, snapshot_id)
    if snapshot is None:
        raise CvError(404, "снимок резюме не найден")
    return snapshot


async def rename(session: AsyncSession, item: CvSnapshot | CvFile, name: str) -> None:
    if not name.strip():
        raise CvError(422, "название обязательно")
    item.name = name.strip()
    item.updated_at = func.now()
    await session.flush()
    await session.refresh(item)  # the stored `updated_at`


async def find_snapshot(session: AsyncSession, snapshot_id: int | None) -> CvSnapshot | None:
    return await session.get(CvSnapshot, snapshot_id) if snapshot_id else None


async def all_snapshots(session: AsyncSession) -> list[CvSnapshot]:
    """Newest first, without the heavy columns (the application dialog, spec 016 §8)."""
    return list(
        await session.scalars(
            select(CvSnapshot)
            .options(
                defer(CvSnapshot.markdown),
                defer(CvSnapshot.plain_text),
                defer(CvSnapshot.resolved),
                defer(CvSnapshot.experience),
            )
            .order_by(CvSnapshot.created_at.desc(), CvSnapshot.id.desc())
        )
    )


@dataclass
class SnapshotLinks:
    """What a snapshot was taken from (spec 016 §3, 017 §3, 020 §6)."""

    variant: CvVariant | None
    document: CvDocument | None
    version: CvProfileVersion | None


async def links_of(session: AsyncSession, snapshot: CvSnapshot) -> SnapshotLinks:
    variant = (
        await session.get(CvVariant, snapshot.cv_variant_id) if snapshot.cv_variant_id else None
    )
    document = (
        await session.get(CvDocument, snapshot.document_id)
        if snapshot.document_id is not None
        else None
    )
    version = (
        await session.get(CvProfileVersion, snapshot.profile_version_id)
        if snapshot.profile_version_id
        else None
    )
    return SnapshotLinks(variant, document, version)


async def children_of(session: AsyncSession, snapshot_id: int) -> list[CvVariant]:
    return list(
        await session.scalars(
            select(CvVariant)
            .where(CvVariant.parent_snapshot_id == snapshot_id)
            .order_by(CvVariant.id)
        )
    )


async def delete_snapshot(session: AsyncSession, snapshot_id: int) -> list[str]:
    """Applications keep their files (spec 016 §3.3); children are flattened onto the snapshot's
    base and keep their profile (spec 017 §5.4). Returns the paths nobody needs now."""
    snapshot = await get_snapshot(session, snapshot_id)
    for child in await children_of(session, snapshot.id):
        child.overrides = cv_domain.clean(merge(snapshot.overrides or {}, child.overrides))
        child.parent_snapshot_id = None
        child.updated_at = func.now()
    await session.flush()
    paths = [p for p in (snapshot.pdf_path, snapshot.source_path) if p]
    await session.delete(snapshot)
    await session.flush()
    return await unreferenced(session, paths)


def snapshot_match(snapshot: CvSnapshot, skills: Any, registry: Registry) -> Match | None:
    """Against the experience frozen in the snapshot (spec 016 §8)."""
    return match(skills, snapshot.experience, registry) if snapshot.experience else None


# --- what is still needed (spec 016 §10) ---------------------------------------------------------


async def unreferenced(session: AsyncSession, paths: Iterable[str]) -> list[str]:
    """Of these files in `uploads/`, the ones no application or library item points to."""
    paths = {p for p in paths if p}
    if not paths:
        return []
    used: set[str] = set()
    for column_set in (
        (Application.resume_path, Application.resume_source_path),
        (CvSnapshot.pdf_path, CvSnapshot.source_path),
        (CvFile.path,),
    ):
        for column in column_set:
            used.update(await session.scalars(select(column).where(column.in_(paths))))
    return sorted(paths - used)


async def release(session: AsyncSession, released: Released) -> list[str]:
    """After applications are deleted: their snapshots, and files uploaded with an application,
    left without applications go too (§3.3, §4.3). Returns the files nobody needs now."""
    paths = list(released.paths)

    async def orphans(model: Any, column: Any, ids: set[int]) -> list[Any]:
        if not ids:
            return []
        used = set(await session.scalars(select(column).where(column.in_(ids))))
        rows = await session.scalars(select(model).where(model.id.in_(ids - used)))
        return list(rows)

    for snapshot in await orphans(CvSnapshot, Application.cv_snapshot_id, released.snapshot_ids):
        if snapshot.origin == "manual":  # taken by hand, kept (§3.3)
            continue
        if await children_of(session, snapshot.id):  # a base of variants (spec 017 §5)
            continue
        paths += [p for p in (snapshot.pdf_path, snapshot.source_path) if p]
        await session.delete(snapshot)
    for item in await orphans(CvFile, Application.cv_file_id, released.file_ids):
        if item.origin == "application":
            paths.append(item.path)
            await session.delete(item)
    await session.flush()
    return await unreferenced(session, paths)
