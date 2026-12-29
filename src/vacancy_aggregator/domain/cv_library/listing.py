"""The library list: rows, filters, sort, pages (spec 016 §5, §6)."""

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from vacancy_aggregator.cv.edits import summarize as summarize_edits
from vacancy_aggregator.db.models import (
    Application,
    CvFile,
    CvSnapshot,
    Vacancy,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import cv_documents
from vacancy_aggregator.domain.cv_library import external as external_cv
from vacancy_aggregator.skills.registry import Registry

from .common import PAGE_SIZE, RECENT_APPLICATIONS, Kind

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


class AttachedExternalCv(BaseModel):
    id: int
    platform: str
    name: str


class LibraryItem(BaseModel):
    specializations: list[str]
    note: str | None
    key: str  # "v:1", "d:1", "s:1", "f:1"
    kind: Kind
    id: int
    name: str
    lang: str | None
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
    edits: int = 0  # a variant's own edits (spec 009 §4.5)
    edits_summary: list[str] = []
    external_cvs: list[AttachedExternalCv] = []


class LibraryQuery(BaseModel):
    q: str = ""
    kinds: list[Kind] = []
    langs: list[str] = []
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
                defer(CvSnapshot.alt),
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

    external_cvs = await external_cv.list_external_cvs(session)
    external_cvs_by_variant = external_cv.group_external_cvs(external_cvs, lambda cv: cv.variant_id)
    external_cvs_by_snapshot = external_cv.group_external_cvs(
        external_cvs, lambda cv: cv.snapshot_id
    )

    out: list[LibraryItem] = []
    bases = await cv_domain.Bases(session).load()
    snapshot_names = {s.id: s.name for s in snapshots}
    for v in variants:
        profile, _, resolution = await cv_domain.resolve_variant(session, v, registry, bases=bases)
        edits = summarize_edits(v.overrides, profile)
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
            "note": v.note,
            "specializations": v.specializations,
            "lang": resolution.cv.lang,
            "parent_key": parent_key,
            "base": base_name,
            "vacancy": bound.get(v.vacancy_id) if v.vacancy_id else None,
            "created_at": v.created_at,
            "updated_at": v.updated_at,
            "errors": len(resolution.errors),
            "warnings": len(resolution.issues) - len(resolution.errors),
            "file": None,
            "snapshots_count": snapshot_counts.get(f"v:{v.id}", 0),
            "edits": edits.count,
            "edits_summary": edits.summary,
            "external_cvs": [
                AttachedExternalCv(id=cv.id, platform=cv.platform, name=cv.name)
                for cv in external_cvs_by_variant.get(v.id, [])
            ],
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
            "note": d.note,
            "specializations": d.specializations,
            "lang": d.lang,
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
            "note": s.note,
            "specializations": s.specializations,
            "lang": s.lang,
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
            "external_cvs": [
                AttachedExternalCv(id=cv.id, platform=cv.platform, name=cv.name)
                for cv in external_cvs_by_snapshot.get(s.id, [])
            ],
        }
        out.append(LibraryItem(**_with_applications(item, of_snapshot.get(s.id, []))))
    for f in files:
        item = {
            "key": f"f:{f.id}",
            "kind": "file",
            "id": f.id,
            "name": f.name,
            "note": f.note,
            "specializations": f.specializations,
            "lang": f.lang,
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
