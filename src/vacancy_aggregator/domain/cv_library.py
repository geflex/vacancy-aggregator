"""The resume library: variants, their snapshots and uploaded files (spec 016)."""

import copy
import hashlib
import io
import json
import zipfile
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from vacancy_aggregator.cv.divergence import Divergence, divergence
from vacancy_aggregator.cv.match import Match, match, variant_experience
from vacancy_aggregator.cv.model import Profile, merge
from vacancy_aggregator.cv.render import TemplateError, render
from vacancy_aggregator.cv.resolve import Issue, ResolvedCv, resolve
from vacancy_aggregator.db.models import (
    Application,
    CvDocument,
    CvFile,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
    Vacancy,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import cv_documents
from vacancy_aggregator.domain.applications import Released, ResumeStore, StoredFile
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.llm.resume import ResumeFileError, pdf_text
from vacancy_aggregator.skills.registry import Registry

Kind = Literal["variant", "document", "snapshot", "file"]
LEVELS = ("junior", "middle", "senior", "lead")
PAGE_SIZE = 100
RECENT_APPLICATIONS = 20  # listed in a row's tooltip (spec 016 §5.3)


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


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


# --- files (spec 016 §4) -------------------------------------------------------------------------


async def get_file(session: AsyncSession, file_id: int) -> CvFile:
    item = await session.get(CvFile, file_id)
    if item is None:
        raise CvError(404, "файл резюме не найден")
    return item


async def add_file(
    session: AsyncSession,
    resumes: ResumeStore,
    name: str,
    content_type: str,
    chunks: AsyncIterator[bytes],
    *,
    origin: str,
    title: str | None = None,
    lang: str | None = None,
    level: str | None = None,
) -> tuple[CvFile, list[str]]:
    """Upload a file; one with the same content already in the library is reused (§4.2).
    Returns the item and the paths written for it."""
    _check_props(lang, level)
    stored = await resumes.save(name, content_type, chunks)
    digest = sha256_of(resumes.path(stored.path).read_bytes())
    existing = await session.scalar(
        select(CvFile).where(CvFile.sha256 == digest).order_by(CvFile.id).limit(1)
    )
    if existing is not None:
        resumes.delete(stored.path)
        return existing, []
    item = CvFile(
        name=(title or "").strip() or Path(stored.name).stem,
        filename=stored.name,
        content_type=stored.content_type,
        size=stored.size,
        path=stored.path,
        sha256=digest,
        lang=lang,
        level=level,
        origin=origin,
    )
    session.add(item)
    await session.flush()
    return item, [stored.path]


def _check_props(lang: str | None, level: str | None) -> None:
    if lang is not None and lang not in ("ru", "en"):
        raise CvError(422, "язык: ru или en")
    if level is not None and level not in LEVELS:
        raise CvError(422, f"уровень: {', '.join(LEVELS)}")


_UNSET: Any = object()


async def update_file(
    session: AsyncSession,
    file_id: int,
    *,
    name: str | None = None,
    lang: str | None = _UNSET,
    level: str | None = _UNSET,
    note: str | None = None,
) -> CvFile:
    item = await get_file(session, file_id)
    _check_props(None if lang is _UNSET else lang, None if level is _UNSET else level)
    if name is not None:
        await rename(session, item, name)
    if lang is not _UNSET:
        item.lang = lang
    if level is not _UNSET:
        item.level = level
    if note is not None:
        item.note = note
    item.updated_at = func.now()
    await session.flush()
    await session.refresh(item)
    return item


def file_stored(item: CvFile) -> StoredFile:
    return StoredFile(item.filename, item.content_type, item.size, item.path)


async def delete_file(session: AsyncSession, file_id: int) -> list[str]:
    item = await get_file(session, file_id)
    path = item.path
    await session.delete(item)
    await session.flush()
    return await unreferenced(session, [path])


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


# --- moving old applications in (spec 016 §3.4, §4.2) --------------------------------------------


async def backfill(session: AsyncSession, resumes: ResumeStore, registry: Registry) -> int:
    """Every application without a library item gets one; idempotent. Returns how many."""
    applications = list(
        await session.scalars(
            select(Application)
            .where(Application.cv_snapshot_id.is_(None), Application.cv_file_id.is_(None))
            .order_by(Application.id)
        )
    )
    done = 0
    for application in applications:
        if application.cv_variant_id is not None or application.resume_source_path:
            application.cv_snapshot_id = (await _legacy_snapshot(session, application, registry)).id
            done += 1
            continue
        path = resumes.path(application.resume_path)
        if not path.is_file():
            continue
        digest = sha256_of(path.read_bytes())
        item = await session.scalar(
            select(CvFile).where(CvFile.sha256 == digest).order_by(CvFile.id).limit(1)
        )
        if item is None:
            item = CvFile(
                name=Path(application.resume_name).stem,
                filename=application.resume_name,
                content_type=application.resume_type,
                size=application.resume_size,
                path=application.resume_path,
                sha256=digest,
                origin="application",
                created_at=application.applied_at,
                updated_at=application.applied_at,
            )
            session.add(item)
            await session.flush()
        application.cv_file_id = item.id
        done += 1
    await session.flush()
    return done


async def _legacy_snapshot(
    session: AsyncSession, application: Application, registry: Registry
) -> CvSnapshot:
    """The PDF and source are the application's (what was sent); the rest — the variant as it
    is now, if it is still there."""
    variant = (
        await session.get(CvVariant, application.cv_variant_id)
        if application.cv_variant_id
        else None
    )
    snapshot = CvSnapshot(
        name=variant.name if variant else Path(application.resume_name).stem,
        cv_variant_id=variant.id if variant else None,
        pdf_name=application.resume_name,
        pdf_path=application.resume_path,
        pdf_size=application.resume_size,
        source_name=application.resume_source_name,
        source_type=application.resume_source_type,
        source_path=application.resume_source_path,
        created_at=application.applied_at,
        updated_at=application.applied_at,
    )
    if variant is not None:
        try:
            profile, _, resolution = await cv_domain.resolve_variant(session, variant, registry)
            snapshot.lang = resolution.cv.lang
            snapshot.level = resolution.cv.level
            snapshot.resolved = resolution.model_dump(mode="json", exclude={"elements"})
            snapshot.experience = variant_experience(profile, resolution, registry, date.today())
            snapshot.errors = len(resolution.errors)
            snapshot.warnings = len(resolution.issues) - len(resolution.errors)
            snapshot.markdown = await _text(session, variant, registry, "markdown")
            snapshot.plain_text = await _text(session, variant, registry, "text")
        except Exception:  # a broken profile must not stop the API from starting
            pass
    session.add(snapshot)
    await session.flush()
    return snapshot


# --- copying (spec 016 §7) -----------------------------------------------------------------------


async def copy_variant(
    session: AsyncSession,
    variant_id: int,
    *,
    name: str | None = None,
    parent_id: int | None = _UNSET,
    vacancy_id: int | None = None,
) -> CvVariant:
    """Same overrides, by default the same parent; children are not copied."""
    source = await cv_domain.get_variant(session, variant_id)
    return await cv_domain.create_variant(
        session,
        (name or "").strip() or f"{source.name} (копия)",
        parent_id=source.parent_id if parent_id is _UNSET else parent_id,
        vacancy_id=vacancy_id,
        overrides=copy.deepcopy(source.overrides),
    )


# --- snapshots as a base (spec 017) --------------------------------------------------------------

NO_BASE = "снимок сделан до версий профиля — копировать его и наследоваться от него нельзя"


NO_BASE_DOCUMENT = "снимок TeX-документа не основан на профиле — копировать его можно как TeX"


def _require_base(snapshot: CvSnapshot) -> int:
    if snapshot.document_id is not None:
        raise CvError(409, NO_BASE_DOCUMENT)
    if snapshot.overrides is None or snapshot.profile_version_id is None:
        raise CvError(409, NO_BASE)
    return snapshot.profile_version_id


async def _pin(session: AsyncSession, snapshot: CvSnapshot, base: str) -> int | None:
    """The version a copy is pinned to: the snapshot's for «как в снимке», unless it is the
    current one anyway (spec 017 §5.2)."""
    version_id = _require_base(snapshot)
    if base not in ("snapshot", "current"):
        raise CvError(422, "основа: snapshot или current")
    if base == "current":
        return None
    current = await cv_domain.ensure_version(session)
    version = await cv_domain.get_version(session, version_id)
    return None if current.document_hash == version.document_hash else version_id


async def copy_snapshot(
    session: AsyncSession,
    snapshot_id: int,
    *,
    name: str | None = None,
    vacancy_id: int | None = None,
    base: str = "snapshot",
    child: bool = False,
) -> CvVariant:
    """A copy (own overrides = the snapshot's base) or a child (inherits it) of a snapshot."""
    snapshot = await get_snapshot(session, snapshot_id)
    pin = await _pin(session, snapshot, base)
    default = f"{snapshot.name} — наследник" if child else f"{snapshot.name} (копия)"
    variant = await cv_domain.create_variant(
        session,
        (name or "").strip() or default,
        vacancy_id=vacancy_id,
        overrides={} if child else copy.deepcopy(snapshot.overrides or {}),
    )
    variant.parent_snapshot_id = snapshot.id if child else None
    variant.profile_version_id = pin
    await session.flush()
    await session.refresh(variant)
    return variant


async def rebase(session: AsyncSession, variant_id: int) -> CvVariant:
    """The chain's root moves to the current profile; overrides stay (spec 017 §6)."""
    variant = await cv_domain.get_variant(session, variant_id)
    root = (await cv_domain.Bases(session).of(variant)).root
    if root.profile_version_id is None:
        raise CvError(409, "вариант уже на текущем профиле")
    root.profile_version_id = None
    root.updated_at = func.now()
    await session.flush()
    await session.refresh(variant)
    return variant


async def _text_of(session: AsyncSession, cv: ResolvedCv) -> str | None:
    try:
        template = await cv_domain.template_for(session, cv.layout.text_template, "text")
        return render(cv, template)
    except (CvError, TemplateError):
        return None


class VariantDivergence(BaseModel):
    pinned: bool
    version_number: int | None
    version_date: datetime | None
    current_number: int
    report: Divergence | None
    count: int  # changes in the report, for the editor's banner


def _count(report: Divergence) -> int:
    return (
        len(report.changes)
        + len(report.skills_added)
        + len(report.skills_removed)
        + len(report.orphans)
        + len(report.new_errors)
    )


async def variant_divergence(
    session: AsyncSession, variant_id: int, registry: Registry
) -> VariantDivergence:
    """A pinned variant against the same overrides on the current profile (spec 017 §6, §7)."""
    variant = await cv_domain.get_variant(session, variant_id)
    bases = await cv_domain.Bases(session).load()
    base = await bases.of(variant)
    current = await cv_domain.ensure_version(session)
    if base.version is None:
        return VariantDivergence(
            pinned=False,
            version_number=None,
            version_date=None,
            current_number=current.number,
            report=None,
            count=0,
        )
    today = date.today()
    old = resolve(base.profile, base.merged, registry, today)
    assert bases.current is not None
    new = resolve(bases.current, base.merged, registry, today)
    report = divergence(
        old.cv,
        new.cv,
        old.issues,
        new.issues,
        await _text_of(session, old.cv),
        await _text_of(session, new.cv),
    )
    return VariantDivergence(
        pinned=True,
        version_number=base.version.number,
        version_date=base.version.created_at,
        current_number=current.number,
        report=report,
        count=_count(report),
    )


class SnapshotDivergence(BaseModel):
    has_base: bool
    version_number: int | None
    version_date: datetime | None
    current_number: int
    same_version: bool
    report: Divergence | None


async def snapshot_divergence(
    session: AsyncSession, snapshot_id: int, registry: Registry
) -> SnapshotDivergence:
    """The snapshot against its base on the current profile — what a copy on the current
    profile would change (spec 017 §5.2, §7)."""
    snapshot = await get_snapshot(session, snapshot_id)
    current = await cv_domain.ensure_version(session)
    if snapshot.overrides is None or snapshot.profile_version_id is None:
        return SnapshotDivergence(
            has_base=False,
            version_number=None,
            version_date=None,
            current_number=current.number,
            same_version=False,
            report=None,
        )
    version = await cv_domain.get_version(session, snapshot.profile_version_id)
    profile = Profile.model_validate((await cv_domain.get_profile(session)).document)
    new = resolve(profile, snapshot.overrides, registry, date.today())
    try:
        old_cv = ResolvedCv.model_validate((snapshot.resolved or {})["cv"])
        old_issues = [Issue.model_validate(i) for i in (snapshot.resolved or {}).get("issues", [])]
    except (KeyError, ValidationError):  # the model changed since: compare by the base
        old = resolve(
            Profile.model_validate(version.document), snapshot.overrides, registry, date.today()
        )
        old_cv, old_issues = old.cv, old.issues
    report = divergence(
        old_cv, new.cv, old_issues, new.issues, snapshot.plain_text, await _text_of(session, new.cv)
    )
    return SnapshotDivergence(
        has_base=True,
        version_number=version.number,
        version_date=version.created_at,
        current_number=current.number,
        same_version=version.document_hash == current.document_hash,  # spec 024 §3
        report=report,
    )


# --- applications that used a resume (spec 016 §5) ----------------------------------------------

type UsedBy = tuple[Application, str, str | None]  # the application, vacancy title, company


async def _applications_where(session: AsyncSession, clause: Any) -> list[UsedBy]:
    company = Vacancy.effective_metadata["company"].astext
    rows = await session.execute(
        select(Application, Vacancy.effective_title, company)
        .join(Vacancy, Vacancy.id == Application.vacancy_id)
        .where(clause)
        .order_by(Application.applied_at.desc())
    )
    return [(a, title, comp) for a, title, comp in rows]


async def snapshot_applications(session: AsyncSession, snapshot_id: int) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_snapshot_id == snapshot_id)


async def snapshots_applications(session: AsyncSession, snapshot_ids: list[int]) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_snapshot_id.in_(snapshot_ids))


async def file_applications(session: AsyncSession, file_id: int) -> list[UsedBy]:
    return await _applications_where(session, Application.cv_file_id == file_id)


async def all_files(session: AsyncSession) -> list[CvFile]:
    """Newest first (the application dialog, spec 016 §8)."""
    return list(
        await session.scalars(select(CvFile).order_by(CvFile.created_at.desc(), CvFile.id.desc()))
    )


# --- the list (spec 016 §5, §6) ------------------------------------------------------------------


class LibraryVacancy(BaseModel):
    id: int
    title: str
    company: str | None


class LibraryApplication(BaseModel):
    vacancy_id: int
    title: str
    company: str | None
    stage: str
    outcome: str | None
    applied_at: datetime


class LibraryFileInfo(BaseModel):
    name: str
    size: int
    content_type: str


class LibraryItem(BaseModel):
    key: str  # "v:1", "d:1", "s:1", "f:1"
    kind: Kind
    id: int
    name: str
    lang: str | None
    level: str | None
    # In the tree: a variant's parent, a snapshot's variant or document, a document's base.
    parent_key: str | None
    base: str | None  # the name of the parent variant / the snapshot's variant or document
    vacancy: LibraryVacancy | None  # bound to a variant
    applications: list[LibraryApplication]  # the most recent ones
    applications_count: int
    advanced_count: int  # went past «откликнулся» or got an outcome other than ignored
    offer_count: int
    last_applied_at: datetime | None
    created_at: datetime
    updated_at: datetime
    errors: int
    warnings: int
    file: LibraryFileInfo | None
    snapshots_count: int = 0
    matched: bool = True  # false: shown only as an ancestor of a matching one (tree)
    origin: str | None = None
    build_failed: bool = False  # a TeX document whose saved text does not build (spec 020 §7)
    build_pages: int | None = None


class LibraryQuery(BaseModel):
    q: str = ""
    kinds: list[Kind] = []
    langs: list[str] = []
    levels: list[str] = []
    base_id: int | None = None
    applied: bool | None = None
    stages: list[str] = []
    outcomes: list[str] = []
    date_field: Literal["applied", "updated"] = "updated"
    date_from: date | None = None
    date_to: date | None = None
    errors: bool = False
    build_errors: bool = False  # TeX documents that do not build (spec 020 §7)
    sort: Literal["updated", "applied", "name", "applications"] = "updated"
    order: Literal["asc", "desc"] = "desc"
    view: Literal["tree", "list"] = "tree"
    page: int = 1


class LibraryPage(BaseModel):
    items: list[LibraryItem]
    matched: int  # items matching the filters
    total: int  # what is paged: items (list) or roots (tree)
    page: int
    pages: int


def _advanced(a: LibraryApplication) -> bool:
    return a.stage != "applied" or a.outcome in ("rejected", "offer")


def _with_applications(item: dict[str, Any], apps: list[LibraryApplication]) -> dict[str, Any]:
    apps = sorted(apps, key=lambda a: a.applied_at, reverse=True)
    item.update(
        applications=apps,
        applications_count=len(apps),
        advanced_count=sum(_advanced(a) for a in apps),
        offer_count=sum(a.outcome == "offer" for a in apps),
        last_applied_at=apps[0].applied_at if apps else None,
    )
    return item


async def _items(session: AsyncSession, registry: Registry) -> list[LibraryItem]:
    variants = await cv_domain.all_variants(session)
    by_id = {v.id: v for v in variants}
    snapshots = list(
        await session.scalars(
            select(CvSnapshot).options(
                defer(CvSnapshot.markdown),
                defer(CvSnapshot.plain_text),
                defer(CvSnapshot.resolved),
                defer(CvSnapshot.experience),
            )
        )
    )
    files = list(await session.scalars(select(CvFile)))
    documents = await cv_documents.all_documents(session)
    company = Vacancy.effective_metadata["company"].astext
    rows = (
        await session.execute(
            select(
                Application.cv_variant_id,
                Application.cv_snapshot_id,
                Application.cv_file_id,
                Application.vacancy_id,
                Application.stage,
                Application.outcome,
                Application.applied_at,
                Vacancy.effective_title,
                company,
            ).join(Vacancy, Vacancy.id == Application.vacancy_id)
        )
    ).all()
    of_variant: dict[int, list[LibraryApplication]] = {}
    of_snapshot: dict[int, list[LibraryApplication]] = {}
    of_file: dict[int, list[LibraryApplication]] = {}
    for r in rows:
        a = LibraryApplication(
            vacancy_id=r.vacancy_id,
            title=r.effective_title,
            company=r[8] or None,
            stage=r.stage,
            outcome=r.outcome,
            applied_at=r.applied_at,
        )
        for key, target in (
            (r.cv_variant_id, of_variant),
            (r.cv_snapshot_id, of_snapshot),
            (r.cv_file_id, of_file),
        ):
            if key is not None:
                target.setdefault(key, []).append(a)
    of_document: dict[int, list[LibraryApplication]] = {}
    for s in snapshots:
        if s.document_id is not None:
            of_document.setdefault(s.document_id, []).extend(of_snapshot.get(s.id, []))
    bound_ids = {v.vacancy_id for v in variants if v.vacancy_id}
    bound_ids |= {d.vacancy_id for d in documents if d.vacancy_id}
    bound: dict[int, LibraryVacancy] = {}
    if bound_ids:
        for vid, title, comp in await session.execute(
            select(Vacancy.id, Vacancy.effective_title, company).where(Vacancy.id.in_(bound_ids))
        ):
            bound[vid] = LibraryVacancy(id=vid, title=title, company=comp or None)
    snapshot_counts: dict[str, int] = {}
    for s in snapshots:
        if (owner := _snapshot_owner(s)) is not None:
            snapshot_counts[owner] = snapshot_counts.get(owner, 0) + 1

    out: list[LibraryItem] = []
    bases = await cv_domain.Bases(session).load()
    snapshot_names = {s.id: s.name for s in snapshots}
    for v in variants:
        _, _, resolution = await cv_domain.resolve_variant(session, v, registry, bases=bases)
        parent = by_id.get(v.parent_id) if v.parent_id else None
        parent_key, base_name = (f"v:{parent.id}", parent.name) if parent else (None, None)
        if v.parent_snapshot_id in snapshot_names:  # spec 017 §5.1
            parent_key = f"s:{v.parent_snapshot_id}"
            base_name = f"снимок «{snapshot_names[v.parent_snapshot_id]}»"
        item = {
            "key": f"v:{v.id}",
            "kind": "variant",
            "id": v.id,
            "name": v.name,
            "lang": resolution.cv.lang,
            "level": resolution.cv.level,
            "parent_key": parent_key,
            "base": base_name,
            "vacancy": bound.get(v.vacancy_id) if v.vacancy_id else None,
            "created_at": v.created_at,
            "updated_at": v.updated_at,
            "errors": len(resolution.errors),
            "warnings": len(resolution.issues) - len(resolution.errors),
            "file": None,
            "snapshots_count": snapshot_counts.get(f"v:{v.id}", 0),
        }
        out.append(LibraryItem(**_with_applications(item, of_variant.get(v.id, []))))
    docs_by_id = {d.id: d for d in documents}
    for d in documents:
        parent_key = base_name = None
        if d.source_variant_id in by_id:
            parent_key, base_name = f"v:{d.source_variant_id}", by_id[d.source_variant_id].name
        elif d.source_snapshot_id in snapshot_names:
            parent_key = f"s:{d.source_snapshot_id}"
            base_name = f"снимок «{snapshot_names[d.source_snapshot_id]}»"
        item = {
            "key": f"d:{d.id}",
            "kind": "document",
            "id": d.id,
            "name": d.name,
            "lang": d.lang,
            "level": d.level,
            "parent_key": parent_key,
            "base": base_name,
            "vacancy": bound.get(d.vacancy_id) if d.vacancy_id else None,
            "created_at": d.created_at,
            "updated_at": d.updated_at,
            "errors": 0,
            "warnings": 0,
            "file": None,
            "snapshots_count": snapshot_counts.get(f"d:{d.id}", 0),
            "build_failed": d.build_ok is False,
            "build_pages": d.build_pages,
        }
        out.append(LibraryItem(**_with_applications(item, of_document.get(d.id, []))))
    for s in snapshots:
        variant = by_id.get(s.cv_variant_id) if s.cv_variant_id else None
        document = docs_by_id.get(s.document_id) if s.document_id else None
        base = variant or document
        item = {
            "key": f"s:{s.id}",
            "kind": "snapshot",
            "id": s.id,
            "name": s.name,
            "lang": s.lang,
            "level": s.level,
            "parent_key": _snapshot_owner(s) if base else None,
            "base": base.name if base else None,
            "vacancy": None,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
            "errors": s.errors,
            "warnings": s.warnings,
            "file": LibraryFileInfo(
                name=s.pdf_name, size=s.pdf_size, content_type="application/pdf"
            ),
        }
        out.append(LibraryItem(**_with_applications(item, of_snapshot.get(s.id, []))))
    for f in files:
        item = {
            "key": f"f:{f.id}",
            "kind": "file",
            "id": f.id,
            "name": f.name,
            "lang": f.lang,
            "level": f.level,
            "parent_key": None,
            "base": None,
            "vacancy": None,
            "created_at": f.created_at,
            "updated_at": f.updated_at,
            "errors": 0,
            "warnings": 0,
            "file": LibraryFileInfo(name=f.filename, size=f.size, content_type=f.content_type),
            "origin": f.origin,
        }
        out.append(LibraryItem(**_with_applications(item, of_file.get(f.id, []))))
    return out


def _snapshot_owner(snapshot: CvSnapshot) -> str | None:
    if snapshot.cv_variant_id is not None:
        return f"v:{snapshot.cv_variant_id}"
    if snapshot.document_id is not None:
        return f"d:{snapshot.document_id}"
    return None


def _descendants(items: list[LibraryItem], base_key: str) -> set[str]:
    children: dict[str | None, list[str]] = {}
    for i in items:
        children.setdefault(i.parent_key, []).append(i.key)
    out, stack = set(), [base_key]
    while stack:
        key = stack.pop()
        if key in out:
            continue
        out.add(key)
        stack.extend(children.get(key, []))
    return out


def _in_range(day: date, q: LibraryQuery) -> bool:
    return (q.date_from is None or day >= q.date_from) and (q.date_to is None or day <= q.date_to)


def _matches(
    item: LibraryItem, apps: list[LibraryApplication], q: LibraryQuery, subtree: set[str] | None
) -> bool:
    if q.kinds and item.kind not in q.kinds:
        return False
    if q.langs and item.lang not in q.langs:
        return False
    if q.levels and item.level not in q.levels:
        return False
    if subtree is not None and item.key not in subtree:
        return False
    if q.applied is not None and (item.applications_count > 0) != q.applied:
        return False
    if q.stages and not any(a.stage in q.stages for a in apps):
        return False
    if q.outcomes and not any(a.outcome in q.outcomes for a in apps):
        return False
    if q.date_from or q.date_to:
        if q.date_field == "updated":
            if not _in_range(item.updated_at.date(), q):
                return False
        elif not any(_in_range(a.applied_at.date(), q) for a in apps):
            return False
    if q.errors and not item.errors:
        return False
        return False
    if q.build_errors and not item.build_failed:
        return False
    if needle := q.q.strip().lower():
        haystack = [item.name]
        if item.vacancy:
            haystack += [item.vacancy.title, item.vacancy.company or ""]
        for a in apps:
            haystack += [a.title, a.company or ""]
        if not any(needle in h.lower() for h in haystack):
            return False
    return True


def _sort_key(q: LibraryQuery) -> Any:
    epoch = datetime.min.replace(tzinfo=None)

    def naive(value: datetime | None) -> datetime:
        return value.replace(tzinfo=None) if value else epoch

    def key(item: LibraryItem) -> Any:
        if q.sort == "name":
            return item.name.lower()
        if q.sort == "applications":
            return item.applications_count
        if q.sort == "applied":
            return naive(item.last_applied_at)
        return naive(item.updated_at)

    return key


def _sorted(items: Iterable[LibraryItem], q: LibraryQuery) -> list[LibraryItem]:
    return sorted(items, key=_sort_key(q), reverse=q.order == "desc")


def _pages(total: int) -> int:
    return max(1, -(-total // PAGE_SIZE))


async def library(session: AsyncSession, registry: Registry, q: LibraryQuery) -> LibraryPage:
    """Filters, sorting and pages on the server (§5.4); snapshots are never rebuilt."""
    items = await _items(session, registry)
    # Filters see every application; the response carries the recent ones.
    apps = {i.key: i.applications for i in items}
    subtree = _descendants(items, f"v:{q.base_id}") if q.base_id is not None else None
    matched = [i for i in items if _matches(i, apps[i.key], q, subtree)]
    page = max(1, q.page)
    for item in items:
        item.applications = item.applications[:RECENT_APPLICATIONS]

    if q.view == "list":
        ordered = _sorted(matched, q)
        chunk = ordered[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return LibraryPage(
            items=chunk,
            matched=len(matched),
            total=len(ordered),
            page=page,
            pages=_pages(len(ordered)),
        )

    by_key = {i.key: i for i in items}
    visible: dict[str, LibraryItem] = {}
    for item in matched:
        node: LibraryItem | None = item
        while node is not None and node.key not in visible:
            visible[node.key] = node
            node = by_key.get(node.parent_key) if node.parent_key else None
    matched_keys = {i.key for i in matched}
    shown = [i.model_copy(update={"matched": i.key in matched_keys}) for i in visible.values()]
    children: dict[str | None, list[LibraryItem]] = {}
    for i in shown:
        children.setdefault(i.parent_key, []).append(i)
    rank = {"variant": 0, "document": 1, "snapshot": 2, "file": 3}
    roots = sorted(_sorted(children.get(None, []), q), key=lambda i: rank[i.kind])
    chunk_roots = roots[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    out: list[LibraryItem] = []

    def walk(node: LibraryItem) -> None:
        out.append(node)
        kids = children.get(node.key, [])
        for kid in sorted(_sorted(kids, q), key=lambda i: rank[i.kind]):
            walk(kid)

    for root in chunk_roots:
        walk(root)
    return LibraryPage(
        items=out, matched=len(matched), total=len(roots), page=page, pages=_pages(len(roots))
    )


# --- export / import with files (spec 016 §10) ---------------------------------------------------

_ARCHIVE_JSON = "cv.json"


def _archived(path: str | None) -> str | None:
    return f"files/{path}" if path else None


async def export_archive(session: AsyncSession, resumes: ResumeStore) -> bytes:
    data = await cv_domain.export_all(session)
    snapshots = list(await session.scalars(select(CvSnapshot).order_by(CvSnapshot.id)))
    files = list(await session.scalars(select(CvFile).order_by(CvFile.id)))
    data["snapshots"] = [
        {
            "id": s.id,
            "name": s.name,
            "cv_variant_id": s.cv_variant_id,
            "document_id": s.document_id,
            "lang": s.lang,
            "level": s.level,
            "content_hash": s.content_hash,
            "pdf_name": s.pdf_name,
            "pdf": _archived(s.pdf_path),
            "source_name": s.source_name,
            "source_type": s.source_type,
            "source": _archived(s.source_path),
            "markdown": s.markdown,
            "text": s.plain_text,
            "resolved": s.resolved,
            "experience": s.experience,
            "errors": s.errors,
            "warnings": s.warnings,
            "overrides": s.overrides,
            "profile_version_id": s.profile_version_id,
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
            "filename": f.filename,
            "content_type": f.content_type,
            "sha256": f.sha256,
            "lang": f.lang,
            "level": f.level,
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
        paths = [p for s in snapshots for p in (s.pdf_path, s.source_path) if p]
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
            document_id = imported.documents.get(s.get("document_id"))
            if document_id is not None:  # documents were replaced: link the one it came from
                existing = await session.get(CvSnapshot, hashes[s["content_hash"]])
                if existing is not None and existing.cv_variant_id is None:
                    existing.document_id = document_id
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
        created = CvSnapshot(
            name=str(s.get("name") or stored_pdf.name),
            cv_variant_id=new_ids.get(s.get("cv_variant_id")),
            document_id=imported.documents.get(s.get("document_id")),
            lang=s.get("lang"),
            level=s.get("level"),
            content_hash=s.get("content_hash"),
            pdf_name=stored_pdf.name,
            pdf_path=stored_pdf.path,
            pdf_size=stored_pdf.size,
            source_name=source.name if source else None,
            source_type=source.content_type if source else None,
            source_path=source.path if source else None,
            markdown=s.get("markdown"),
            plain_text=s.get("text"),
            resolved=s.get("resolved"),
            experience=s.get("experience"),
            errors=int(s.get("errors") or 0),
            warnings=int(s.get("warnings") or 0),
            overrides=moved_templates(s.get("overrides")),
            profile_version_id=imported.versions.get(s.get("profile_version_id")),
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
                name=str(f.get("name") or Path(stored.name).stem),
                filename=stored.name,
                content_type=f.get("content_type") or "application/octet-stream",
                size=stored.size,
                path=stored.path,
                sha256=digest,
                lang=f.get("lang") if f.get("lang") in ("ru", "en") else None,
                level=f.get("level") if f.get("level") in LEVELS else None,
                note=str(f.get("note") or ""),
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
