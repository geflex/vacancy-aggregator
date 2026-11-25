"""The resume library: snapshots, copies, profile versions (spec 016, 017, 024)."""

from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import FileResponse, Response

from vacancy_aggregator.api.deps import ResumesDep, SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import _detail, _profile_out, _version_ref, http_error
from vacancy_aggregator.api.schemas import (
    CvCopyIn,
    CvLibraryApplication,
    CvProfileOut,
    CvProfileVersionRestore,
    CvRename,
    CvSnapshotAlt,
    CvSnapshotCopy,
    CvSnapshotOut,
    CvSnapshotTake,
    CvSnapshotTaken,
    CvVariantChild,
    CvVariantDetail,
    CvVariantRef,
)
from vacancy_aggregator.cv.render import (
    OUTPUT_ENGINES,
    SOURCE_TYPES,
    Output,
)
from vacancy_aggregator.db.models import CvSnapshot, CvVariant
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_documents as documents
from vacancy_aggregator.domain import cv_history as history
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.skills import Registry

router = APIRouter(prefix="/cv", tags=["cv"])


# --- the library (spec 016) ----------------------------------------------------------------------


@router.get("/library", response_model=library.LibraryPage)
async def get_library(
    session: SessionDep, store: SkillStoreDep, query: Annotated[library.LibraryQuery, Query()]
) -> library.LibraryPage:
    return await library.library(session, store.load(), query)


@router.post("/variants/{variant_id}/copy", response_model=CvVariantDetail, status_code=201)
async def copy_variant(
    session: SessionDep, store: SkillStoreDep, variant_id: int, body: CvCopyIn
) -> CvVariantDetail:
    extra = {"parent_id": body.parent_id} if "parent_id" in body.model_fields_set else {}
    try:
        variant = await library.copy_variant(
            session, variant_id, name=body.name, vacancy_id=body.vacancy_id, **extra
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _detail(session, variant, store.load())


@router.post("/variants/{variant_id}/children", response_model=CvVariantDetail, status_code=201)
async def variant_child(
    session: SessionDep, store: SkillStoreDep, variant_id: int, body: CvVariantChild
) -> CvVariantDetail:
    """A heir of a variant (spec 016 §7): the same chain, no own overrides."""
    try:
        variant = await library.copy_variant_child(
            session, variant_id, name=body.name, vacancy_id=body.vacancy_id
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _detail(session, variant, store.load())


def _applications(rows: list[library.UsedBy]) -> list[CvLibraryApplication]:
    return [
        CvLibraryApplication(
            vacancy_id=a.vacancy_id,
            title=title,
            company=comp or None,
            stage=a.stage,
            outcome=a.outcome,
            applied_at=a.applied_at,
        )
        for a, title, comp in rows
    ]


async def _lib(call: Any) -> Any:
    try:
        return await call
    except CvError as exc:
        raise http_error(exc) from exc


def _snapshot_out(
    snapshot: CvSnapshot,
    variant: CvVariant | None,
    applications: list[Any],
    *,
    full: bool,
    has_resolved: bool = False,
) -> CvSnapshotOut:
    return CvSnapshotOut(
        id=snapshot.id,
        name=snapshot.name,
        variant=CvVariantRef(id=variant.id, name=variant.name) if variant else None,
        lang=snapshot.lang,
        pdf_name=snapshot.pdf_name,
        pdf_size=snapshot.pdf_size,
        source_name=snapshot.source_name,
        has_markdown=full and snapshot.markdown is not None,
        has_text=full and snapshot.plain_text is not None,
        errors=snapshot.errors,
        warnings=snapshot.warnings,
        created_at=snapshot.created_at,
        updated_at=snapshot.updated_at,
        applications=applications,
        alternates=[
            CvSnapshotAlt(
                lang=alt["lang"],
                pdf_name=alt["pdf_name"],
                pdf_size=alt["pdf_size"],
                source_name=alt.get("source_name"),
            )
            for alt in ([snapshot.alt] if full and snapshot.alt else [])
        ],
        manual=snapshot.origin == "manual",
        has_resolved=has_resolved,
    )


async def _snapshot_detail(session: SessionDep, snapshot: CvSnapshot) -> CvSnapshotOut:
    links = await library.links_of(session, snapshot)
    applications = _applications(await library.snapshot_applications(session, snapshot.id))
    out = _snapshot_out(
        snapshot, links.variant, applications, full=True, has_resolved=snapshot.resolved is not None
    )
    if snapshot.document_id is not None:
        document = links.document
        out.document = CvVariantRef(id=document.id, name=document.name) if document else None
    version = links.version
    out.has_base = snapshot.overrides is not None and version is not None
    out.profile_version = _version_ref(version)
    out.children = [
        CvVariantRef(id=c.id, name=c.name) for c in await library.children_of(session, snapshot.id)
    ]
    return out


@router.post("/variants/{variant_id}/snapshot", response_model=CvSnapshotTaken, status_code=201)
async def take_variant_snapshot(
    session: SessionDep,
    store: SkillStoreDep,
    resumes: ResumesDep,
    variant_id: int,
    body: CvSnapshotTake,
) -> CvSnapshotTaken:
    """«Сделать снимок» without an application (spec 016 §3.2)."""
    variant = await _lib(domain.get_variant(session, variant_id))
    taken = await _lib(
        library.take_snapshot(
            session,
            resumes,
            variant,
            store.load(),
            body.name,
            allow_single_language=body.allow_single_language,
        )
    )
    return CvSnapshotTaken(
        snapshot=await _snapshot_detail(session, taken.snapshot), existing=taken.existing
    )


@router.post("/documents/{document_id}/snapshot", response_model=CvSnapshotTaken, status_code=201)
async def take_document_snapshot(
    session: SessionDep,
    store: SkillStoreDep,
    resumes: ResumesDep,
    document_id: int,
    body: CvSnapshotTake,
) -> CvSnapshotTaken:
    """«Сделать снимок» of a TeX document (spec 016 §3.2, 020 §6)."""
    document = await _lib(documents.get(session, document_id))
    taken = await _lib(
        library.take_document_snapshot(session, resumes, document, store.load(), body.name)
    )
    return CvSnapshotTaken(
        snapshot=await _snapshot_detail(session, taken.snapshot), existing=taken.existing
    )


@router.get("/snapshots/{snapshot_id}/divergence", response_model=library.SnapshotDivergence)
async def snapshot_divergence(
    session: SessionDep, store: SkillStoreDep, snapshot_id: int
) -> library.SnapshotDivergence:
    """What a copy on the current profile would change (spec 017 §5.2, §7)."""
    return await _lib(library.snapshot_divergence(session, snapshot_id, store.load()))


async def _copy_snapshot(
    session: SessionDep, registry: Registry, snapshot_id: int, body: CvSnapshotCopy, child: bool
) -> CvVariantDetail:
    variant = await _lib(
        library.copy_snapshot(
            session,
            snapshot_id,
            name=body.name,
            vacancy_id=body.vacancy_id,
            base=body.base,
            child=child,
        )
    )
    return await _detail(session, variant, registry)


@router.post("/snapshots/{snapshot_id}/copy", response_model=CvVariantDetail, status_code=201)
async def copy_snapshot(
    session: SessionDep, store: SkillStoreDep, snapshot_id: int, body: CvSnapshotCopy
) -> CvVariantDetail:
    return await _copy_snapshot(session, store.load(), snapshot_id, body, child=False)


@router.post("/snapshots/{snapshot_id}/children", response_model=CvVariantDetail, status_code=201)
async def snapshot_child(
    session: SessionDep, store: SkillStoreDep, snapshot_id: int, body: CvSnapshotCopy
) -> CvVariantDetail:
    return await _copy_snapshot(session, store.load(), snapshot_id, body, child=True)


@router.get("/variants/{variant_id}/divergence", response_model=library.VariantDivergence)
async def variant_divergence(
    session: SessionDep, store: SkillStoreDep, variant_id: int
) -> library.VariantDivergence:
    """A pinned variant against the current profile (spec 017 §6)."""
    return await _lib(library.variant_divergence(session, variant_id, store.load()))


@router.post("/variants/{variant_id}/rebase", response_model=CvVariantDetail)
async def rebase(session: SessionDep, store: SkillStoreDep, variant_id: int) -> CvVariantDetail:
    """The chain moves to the current profile (spec 017 §6)."""
    variant = await _lib(library.rebase(session, variant_id))
    return await _detail(session, variant, store.load())


@router.get("/profile/versions", response_model=list[history.VersionRow])
async def profile_versions(session: SessionDep) -> list[history.VersionRow]:
    """The profile's history (spec 024 §5), newest first."""
    return await history.list_versions(session)


@router.get("/profile/versions/{version_id}")
async def profile_version(session: SessionDep, version_id: int) -> dict[str, Any]:
    return domain.version_out(await _lib(domain.get_version(session, version_id)))


@router.get("/profile/versions/{version_id}/diff", response_model=history.VersionDiff)
async def profile_version_diff(
    session: SessionDep, version_id: int, against: int | None = None
) -> history.VersionDiff:
    return await _lib(history.version_diff(session, version_id, against))


@router.get("/profile/versions/{version_id}/restore-preview", response_model=history.RestorePreview)
async def profile_version_restore_preview(
    session: SessionDep, store: SkillStoreDep, version_id: int
) -> history.RestorePreview:
    return await _lib(history.restore_preview(session, version_id, store.load()))


@router.post("/profile/versions/{version_id}/restore", response_model=CvProfileOut)
async def restore_profile_version(
    session: SessionDep, version_id: int, body: CvProfileVersionRestore
) -> CvProfileOut:
    return _profile_out(await _lib(history.restore_version(session, version_id, body.version)))


@router.get("/snapshots", response_model=list[CvSnapshotOut])
async def list_snapshots(session: SessionDep) -> list[CvSnapshotOut]:
    """For the application dialog (spec 016 §8): newest first, without applications."""
    rows = await library.all_snapshots(session)
    variants = {v.id: v for v in await domain.all_variants(session)}
    docs = {d.id: d for d in await documents.all_documents(session)}
    out = []
    for s, has_resolved in rows:
        item = _snapshot_out(
            s,
            variants.get(s.cv_variant_id) if s.cv_variant_id else None,
            [],
            full=False,
            has_resolved=has_resolved,
        )
        if (doc := docs.get(s.document_id) if s.document_id else None) is not None:
            item.document = CvVariantRef(id=doc.id, name=doc.name)
        out.append(item)
    return out


@router.get("/snapshots/{snapshot_id}", response_model=CvSnapshotOut)
async def get_snapshot(session: SessionDep, snapshot_id: int) -> CvSnapshotOut:
    snapshot = await _lib(library.get_snapshot(session, snapshot_id))
    return await _snapshot_detail(session, snapshot)


@router.patch("/snapshots/{snapshot_id}", response_model=CvSnapshotOut)
async def rename_snapshot(session: SessionDep, snapshot_id: int, body: CvRename) -> CvSnapshotOut:
    """Only the name: the content of a snapshot never changes (spec 016 §3.3)."""
    snapshot = await _lib(library.get_snapshot(session, snapshot_id))
    await _lib(library.rename(session, snapshot, body.name))
    return await _snapshot_detail(session, snapshot)


@router.delete("/snapshots/{snapshot_id}", status_code=204)
async def delete_snapshot(
    session: SessionDep, resumes: ResumesDep, tasks: BackgroundTasks, snapshot_id: int
) -> None:
    for path in await _lib(library.delete_snapshot(session, snapshot_id)):
        tasks.add_task(resumes.delete, path)  # after the transaction is committed


def _stored(resumes: Any, path: str | None, media_type: str, name: str, download: bool) -> Response:
    local = resumes.path(path) if path else None
    if local is None or not local.is_file():
        raise HTTPException(404, "файл не найден в хранилище")
    disposition = "attachment" if download else "inline"
    return FileResponse(
        local,
        media_type=media_type,
        headers={"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}"},
    )


def _lang_view(snapshot: CvSnapshot, lang: str | None) -> dict[str, Any]:
    """The snapshot's outputs in the asked language (spec 033 §6.2); it has no such — 404."""
    if lang and lang != snapshot.lang:
        alt = snapshot.alt or {}
        if alt.get("lang") != lang:
            raise HTTPException(404, "у снимка нет этого языка")
        return alt
    return {
        "pdf_path": snapshot.pdf_path,
        "pdf_name": snapshot.pdf_name,
        "pdf_size": snapshot.pdf_size,
        "source_path": snapshot.source_path,
        "source_name": snapshot.source_name,
        "source_type": snapshot.source_type,
        "markdown": snapshot.markdown,
        "plain_text": snapshot.plain_text,
    }


@router.get("/snapshots/{snapshot_id}/pdf")
async def snapshot_pdf(
    session: SessionDep,
    resumes: ResumesDep,
    snapshot_id: int,
    download: bool = True,
    lang: str | None = None,
) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    view = _lang_view(s, lang)
    return _stored(resumes, view["pdf_path"], "application/pdf", view["pdf_name"], download)


@router.get("/snapshots/{snapshot_id}/source")
async def snapshot_source(
    session: SessionDep,
    resumes: ResumesDep,
    snapshot_id: int,
    lang: str | None = None,
) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    view = _lang_view(s, lang)
    if not view.get("source_path") or not view.get("source_name"):
        raise HTTPException(404, "у снимка нет исходника")
    return _stored(
        resumes,
        view["source_path"],
        view.get("source_type") or "text/plain",
        view["source_name"],
        True,
    )


async def _snapshot_text(
    session: SessionDep, snapshot_id: int, output: Output, lang: str | None
) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    view = _lang_view(s, lang)
    body = view["markdown"] if output == "markdown" else view["plain_text"]
    if body is None:
        raise HTTPException(404, "в снимке нет этого вывода")
    _, content_type = SOURCE_TYPES[OUTPUT_ENGINES[output][0]]
    return Response(body, media_type=f"{content_type}; charset=utf-8")


@router.get("/snapshots/{snapshot_id}/markdown")
async def snapshot_markdown(
    session: SessionDep, snapshot_id: int, lang: str | None = None
) -> Response:
    return await _snapshot_text(session, snapshot_id, "markdown", lang)


@router.get("/snapshots/{snapshot_id}/text")
async def snapshot_text(session: SessionDep, snapshot_id: int, lang: str | None = None) -> Response:
    return await _snapshot_text(session, snapshot_id, "text", lang)
