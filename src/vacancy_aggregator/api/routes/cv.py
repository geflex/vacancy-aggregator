"""Resumes: the profile, variants, preview, PDF and source, templates, skills, export
(spec 009 §11, spec 010 §8)."""

from datetime import date
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from vacancy_aggregator.api.deps import ResumesDep, SessionDep, SkillStoreDep
from vacancy_aggregator.api.schemas import (
    CvCopyIn,
    CvDocumentCreate,
    CvDocumentOut,
    CvDocumentPatch,
    CvDocumentPreview,
    CvDocumentSave,
    CvFileOut,
    CvFilePatch,
    CvLibraryApplication,
    CvProfileIn,
    CvProfileOut,
    CvProfileVersionRestore,
    CvRename,
    CvSnapshotCopy,
    CvSnapshotOut,
    CvTemplateCheck,
    CvTemplateCreate,
    CvTemplatePatch,
    CvVacancyRef,
    CvVariantCreate,
    CvVariantDetail,
    CvVariantOut,
    CvVariantPatch,
    CvVariantRef,
    CvVersionRef,
)
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.render import (
    OUTPUT_ENGINES,
    SOURCE_TYPES,
    Output,
    Template,
    output_of,
)
from vacancy_aggregator.cv.resolve import Resolution
from vacancy_aggregator.cv.skills import MySkill, VacancySkill, my_skills, vacancy_skills
from vacancy_aggregator.db.models import (
    Application,
    CvDocument,
    CvFile,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
    Vacancy,
)
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_documents as documents
from vacancy_aggregator.domain import cv_history as history
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.applications import ApplicationError
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.skills import Registry

router = APIRouter(prefix="/cv", tags=["cv"])


def http_error(exc: CvError) -> HTTPException:
    if exc.errors:
        return HTTPException(exc.status, {"message": str(exc), "errors": exc.errors})
    return HTTPException(exc.status, str(exc))


def _profile_out(row: Any) -> CvProfileOut:
    """Through the model: a document stored before new fields gets their defaults."""
    document = Profile.model_validate(row.document).model_dump(mode="json")
    return CvProfileOut(document=document, version=row.version, updated_at=row.updated_at)


async def _vacancy_refs(session: AsyncSession, ids: set[int]) -> dict[int, CvVacancyRef]:
    if not ids:
        return {}
    rows = await session.scalars(select(Vacancy).where(Vacancy.id.in_(ids)))
    return {
        v.id: CvVacancyRef(
            id=v.id,
            title=v.effective_title,
            company=str(v.effective_metadata.get("company") or "") or None,
        )
        for v in rows
    }


def _summary(
    variant: CvVariant, resolution: Resolution, vacancies: dict[int, CvVacancyRef]
) -> dict[str, Any]:
    return {
        "id": variant.id,
        "name": variant.name,
        "parent_id": variant.parent_id,
        "vacancy": vacancies.get(variant.vacancy_id) if variant.vacancy_id else None,
        "lang": resolution.cv.lang,
        "level": resolution.cv.level,
        "updated_at": variant.updated_at,
        "errors": len(resolution.errors),
        "warnings": len(resolution.issues) - len(resolution.errors),
    }


def _version_ref(version: Any) -> CvVersionRef | None:
    if version is None:
        return None
    return CvVersionRef(id=version.id, number=version.number, created_at=version.created_at)


async def _detail(session: AsyncSession, variant: CvVariant, registry: Registry) -> CvVariantDetail:
    bases = await domain.Bases(session).load()
    base = await bases.of(variant)
    _, _, resolution = await domain.resolve_variant(session, variant, registry, bases=bases)
    vacancies = await _vacancy_refs(session, {variant.vacancy_id} if variant.vacancy_id else set())
    snapshot = base.snapshot
    return CvVariantDetail(
        **_summary(variant, resolution, vacancies),
        own=variant.overrides,
        inherited=base.inherited,
        resolution=resolution.model_dump(),
        parent_snapshot=CvVariantRef(id=snapshot.id, name=snapshot.name) if snapshot else None,
        root_id=base.root.id,
        profile_version=_version_ref(base.version),
        profile=base.profile.model_dump(mode="json") if base.version else None,
    )


async def _variant(session: AsyncSession, variant_id: int) -> CvVariant:
    try:
        return await domain.get_variant(session, variant_id)
    except CvError as exc:
        raise http_error(exc) from exc


# --- profile -------------------------------------------------------------------------------------


@router.get("/profile", response_model=CvProfileOut)
async def get_profile(session: SessionDep) -> CvProfileOut:
    return _profile_out(await domain.get_profile(session))


@router.put("/profile", response_model=CvProfileOut)
async def save_profile(session: SessionDep, body: CvProfileIn) -> CvProfileOut:
    try:
        return _profile_out(await domain.save_profile(session, body.document, body.version))
    except CvError as exc:
        raise http_error(exc) from exc


@router.get("/skills", response_model=list[MySkill])
async def get_my_skills(session: SessionDep) -> list[MySkill]:
    """My skills with experience, from the profile (spec 009 §8; for B39)."""
    profile = Profile.model_validate((await domain.get_profile(session)).document)
    return my_skills(profile, date.today())


# --- variants ------------------------------------------------------------------------------------


@router.get("/variants", response_model=list[CvVariantOut])
async def list_variants(session: SessionDep, store: SkillStoreDep) -> list[CvVariantOut]:
    variants = await domain.all_variants(session)
    vacancies = await _vacancy_refs(session, {v.vacancy_id for v in variants if v.vacancy_id})
    registry = store.load()
    out = []
    for variant in variants:
        _, _, resolution = await domain.resolve_variant(session, variant, registry)
        out.append(CvVariantOut(**_summary(variant, resolution, vacancies)))
    return out


@router.post("/variants", response_model=CvVariantDetail, status_code=201)
async def create_variant(
    session: SessionDep, store: SkillStoreDep, body: CvVariantCreate
) -> CvVariantDetail:
    try:
        variant = await domain.create_variant(
            session,
            body.name,
            parent_id=body.parent_id,
            vacancy_id=body.vacancy_id,
            overrides=body.overrides,
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _detail(session, variant, store.load())


@router.get("/variants/{variant_id}", response_model=CvVariantDetail)
async def get_variant(
    session: SessionDep, store: SkillStoreDep, variant_id: int
) -> CvVariantDetail:
    return await _detail(session, await _variant(session, variant_id), store.load())


@router.patch("/variants/{variant_id}", response_model=CvVariantDetail)
async def patch_variant(
    session: SessionDep, store: SkillStoreDep, variant_id: int, body: CvVariantPatch
) -> CvVariantDetail:
    fields = body.model_fields_set
    try:
        variant = await domain.update_variant(
            session,
            variant_id,
            name=body.name,
            overrides=body.overrides,
            detach=body.detach,
            **{k: getattr(body, k) for k in ("parent_id", "vacancy_id") if k in fields},
        )
    except CvError as exc:
        raise http_error(exc) from exc
    return await _detail(session, variant, store.load())


@router.delete("/variants/{variant_id}", status_code=204)
async def delete_variant(session: SessionDep, variant_id: int) -> None:
    try:
        await domain.delete_variant(session, variant_id)
    except CvError as exc:
        raise http_error(exc) from exc


def _file(content: str | bytes, media_type: str, name: str, *, download: bool) -> Response:
    disposition = "attachment" if download else "inline"
    headers = {"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}"}
    return Response(content, media_type=media_type, headers=headers)


async def _build(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    *,
    pdf: bool,
    strict: bool = True,
    template: Template | None = None,
) -> domain.Built:
    try:
        return await domain.build(
            session, variant, registry, pdf=pdf, strict=strict, template=template
        )
    except CvError as exc:
        raise http_error(exc) from exc


def _preview(built: domain.Built) -> Response:
    """HTML is shown as is; LaTeX — as its PDF (spec 010 §8)."""
    if built.engine == "html":
        return HTMLResponse(built.source)
    response = _file(built.pdf, "application/pdf", built.pdf_name, download=False)
    response.headers["X-Cv-Warnings"] = _warnings(built)
    response.headers["X-Cv-Cache"] = "hit" if built.cached else "miss"
    return response


def _warnings(built: domain.Built) -> str:
    return quote("; ".join(i.message for i in built.issues if i.ref == "layout"))


@router.get("/variants/{variant_id}/preview")
async def preview(session: SessionDep, store: SkillStoreDep, variant_id: int) -> Response:
    """Shown even with errors in the resume: they are listed next to it."""
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=False, strict=False)
    if built.engine == "latex":
        built = await _build(session, variant, store.load(), pdf=True, strict=False)
    return _preview(built)


@router.get("/variants/{variant_id}/pdf")
async def pdf(
    session: SessionDep, store: SkillStoreDep, variant_id: int, download: bool = True
) -> Response:
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=True)
    response = _file(built.pdf, "application/pdf", built.pdf_name, download=download)
    response.headers["X-Cv-Warnings"] = _warnings(built)
    response.headers["X-Cv-Cache"] = "hit" if built.cached else "miss"
    return response


@router.get("/variants/{variant_id}/source")
async def source(session: SessionDep, store: SkillStoreDep, variant_id: int) -> Response:
    """The `.tex` or `.html` the PDF is built from (spec 010 §4)."""
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=False)
    return _file(built.source, built.source_type, built.source_name, download=True)


async def _text(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    output: Output,
    template: Template | None = None,
) -> Response:
    try:
        text = await domain.build_text(session, variant, registry, output, template)
    except CvError as exc:
        raise http_error(exc) from exc
    _, content_type = SOURCE_TYPES[OUTPUT_ENGINES[output][0]]
    return Response(text, media_type=f"{content_type}; charset=utf-8")


@router.get("/variants/{variant_id}/markdown")
async def markdown(session: SessionDep, store: SkillStoreDep, variant_id: int) -> Response:
    """The resume through its Markdown template (spec 010 §4.1); shown even with errors."""
    return await _text(session, await _variant(session, variant_id), store.load(), "markdown")


@router.get("/variants/{variant_id}/text")
async def text(session: SessionDep, store: SkillStoreDep, variant_id: int) -> Response:
    """The resume through its TXT template (spec 010 §4.1); shown even with errors."""
    return await _text(session, await _variant(session, variant_id), store.load(), "text")


# --- templates (spec 010 §3) ---------------------------------------------------------------------


@router.get("/templates", response_model=list[Template])
async def list_templates(session: SessionDep) -> list[Template]:
    return await domain.list_templates(session)


@router.post("/templates", response_model=Template, status_code=201)
async def create_template(session: SessionDep, body: CvTemplateCreate) -> Template:
    try:
        return await domain.create_template(session, body.name, body.copy_from)
    except CvError as exc:
        raise http_error(exc) from exc


@router.get("/templates/{template_id}", response_model=Template)
async def get_template(session: SessionDep, template_id: str) -> Template:
    try:
        return await domain.get_template(session, template_id)
    except CvError as exc:
        raise http_error(exc) from exc


@router.put("/templates/{template_id}", response_model=Template)
async def update_template(session: SessionDep, template_id: str, body: CvTemplatePatch) -> Template:
    try:
        return await domain.update_template(session, template_id, name=body.name, body=body.body)
    except CvError as exc:
        raise http_error(exc) from exc


@router.delete("/templates/{template_id}", status_code=204)
async def delete_template(session: SessionDep, template_id: str) -> None:
    try:
        await domain.delete_template(session, template_id)
    except CvError as exc:
        raise http_error(exc) from exc


@router.post("/templates/{template_id}/check")
async def check_template(
    session: SessionDep, store: SkillStoreDep, template_id: str, body: CvTemplateCheck
) -> Response:
    """The variant through an unsaved text of the template: its preview, or the error."""
    try:
        saved = await domain.get_template(session, template_id)
    except CvError as exc:
        raise http_error(exc) from exc
    variant = await _variant(session, body.variant_id)
    template = saved.model_copy(update={"body": body.body})
    if (output := output_of(saved.engine)) != "pdf":
        return await _text(session, variant, store.load(), output, template)
    built = await _build(
        session, variant, store.load(), pdf=saved.engine == "latex", strict=False, template=template
    )
    return _preview(built)


@router.get("/variants/{variant_id}/vacancy-skills", response_model=list[VacancySkill])
async def get_vacancy_skills(
    session: SessionDep, store: SkillStoreDep, variant_id: int
) -> list[VacancySkill]:
    """The linked vacancy's skills against the variant (spec 009 §4.4): its position's, as the
    match score counts them (spec 011 §6.6)."""
    variant = await _variant(session, variant_id)
    vacancy = await session.get(Vacancy, variant.vacancy_id) if variant.vacancy_id else None
    if vacancy is None:
        return []
    registry = store.load()
    profile, merged, resolution = await domain.resolve_variant(session, variant, registry)
    skills = await domain.position_skills(session, vacancy)
    if not isinstance(skills, list):
        return []
    names = [s.get("name") if isinstance(s, dict) else s for s in skills]
    return vacancy_skills(
        [str(n) for n in names if n],
        profile=profile,
        overrides=merged,
        resolution=resolution,
        registry=registry,
    )


# --- export --------------------------------------------------------------------------------------


@router.get("/export")
async def export(session: SessionDep, resumes: ResumesDep, files: bool = False) -> Any:
    """JSON, or with `files` a zip with the snapshots and files of the library (spec 016 §10)."""
    if not files:
        return await domain.export_all(session)
    name = f"cv-{date.today().isoformat()}.zip"
    content = await library.export_archive(session, resumes)
    return _file(content, "application/zip", name, download=True)


@router.post("/import", status_code=204)
async def import_(session: SessionDep, body: dict[str, Any]) -> None:
    try:
        await domain.import_all(session, body)
    except CvError as exc:
        raise http_error(exc) from exc


@router.post("/import-archive", status_code=204)
async def import_archive(
    session: SessionDep, resumes: ResumesDep, archive: Annotated[UploadFile, File()]
) -> None:
    try:
        await library.import_archive(session, resumes, await archive.read())
    except CvError as exc:
        raise http_error(exc) from exc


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


async def _applications(session: AsyncSession, column: Any, item_id: int) -> list[Any]:
    return await _applications_where(session, column == item_id)


async def _applications_where(session: AsyncSession, clause: Any) -> list[Any]:
    company = Vacancy.effective_metadata["company"].astext
    rows = await session.execute(
        select(Application, Vacancy.effective_title, company)
        .join(Vacancy, Vacancy.id == Application.vacancy_id)
        .where(clause)
        .order_by(Application.applied_at.desc())
    )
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
    snapshot: CvSnapshot, variant: CvVariant | None, applications: list[Any], *, full: bool
) -> CvSnapshotOut:
    return CvSnapshotOut(
        id=snapshot.id,
        name=snapshot.name,
        variant=CvVariantRef(id=variant.id, name=variant.name) if variant else None,
        lang=snapshot.lang,
        level=snapshot.level,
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
    )


async def _snapshot_detail(session: AsyncSession, snapshot: CvSnapshot) -> CvSnapshotOut:
    variant = (
        await session.get(CvVariant, snapshot.cv_variant_id) if snapshot.cv_variant_id else None
    )
    applications = await _applications(session, Application.cv_snapshot_id, snapshot.id)
    out = _snapshot_out(snapshot, variant, applications, full=True)
    if snapshot.document_id is not None:
        document = await session.get(CvDocument, snapshot.document_id)
        out.document = CvVariantRef(id=document.id, name=document.name) if document else None
    version = (
        await session.get(CvProfileVersion, snapshot.profile_version_id)
        if snapshot.profile_version_id
        else None
    )
    out.has_base = snapshot.overrides is not None and version is not None
    out.profile_version = _version_ref(version)
    out.children = [
        CvVariantRef(id=c.id, name=c.name) for c in await library.children_of(session, snapshot.id)
    ]
    return out


@router.get("/snapshots/{snapshot_id}/divergence", response_model=library.SnapshotDivergence)
async def snapshot_divergence(
    session: SessionDep, store: SkillStoreDep, snapshot_id: int
) -> library.SnapshotDivergence:
    """What a copy on the current profile would change (spec 017 §5.2, §7)."""
    return await _lib(library.snapshot_divergence(session, snapshot_id, store.load()))


async def _copy_snapshot(
    session: AsyncSession, registry: Registry, snapshot_id: int, body: CvSnapshotCopy, child: bool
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
    rows = await session.scalars(
        select(CvSnapshot)
        .options(
            defer(CvSnapshot.markdown),
            defer(CvSnapshot.plain_text),
            defer(CvSnapshot.resolved),
            defer(CvSnapshot.experience),
        )
        .order_by(CvSnapshot.created_at.desc(), CvSnapshot.id.desc())
    )
    variants = {v.id: v for v in await domain.all_variants(session)}
    docs = {d.id: d for d in await documents.all_documents(session)}
    out = []
    for s in rows:
        item = _snapshot_out(
            s, variants.get(s.cv_variant_id) if s.cv_variant_id else None, [], full=False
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
    await session.refresh(snapshot)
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


@router.get("/snapshots/{snapshot_id}/pdf")
async def snapshot_pdf(
    session: SessionDep, resumes: ResumesDep, snapshot_id: int, download: bool = True
) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    return _stored(resumes, s.pdf_path, "application/pdf", s.pdf_name, download)


@router.get("/snapshots/{snapshot_id}/source")
async def snapshot_source(session: SessionDep, resumes: ResumesDep, snapshot_id: int) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    if not s.source_path or not s.source_name:
        raise HTTPException(404, "у снимка нет исходника")
    return _stored(resumes, s.source_path, s.source_type or "text/plain", s.source_name, True)


async def _snapshot_text(session: AsyncSession, snapshot_id: int, output: Output) -> Response:
    s = await _lib(library.get_snapshot(session, snapshot_id))
    body = s.markdown if output == "markdown" else s.plain_text
    if body is None:
        raise HTTPException(404, "в снимке нет этого вывода")
    _, content_type = SOURCE_TYPES[OUTPUT_ENGINES[output][0]]
    return Response(body, media_type=f"{content_type}; charset=utf-8")


@router.get("/snapshots/{snapshot_id}/markdown")
async def snapshot_markdown(session: SessionDep, snapshot_id: int) -> Response:
    return await _snapshot_text(session, snapshot_id, "markdown")


@router.get("/snapshots/{snapshot_id}/text")
async def snapshot_text(session: SessionDep, snapshot_id: int) -> Response:
    return await _snapshot_text(session, snapshot_id, "text")


async def _file_out(session: AsyncSession, item: CvFile, *, applications: bool = True) -> CvFileOut:
    return CvFileOut(
        id=item.id,
        name=item.name,
        filename=item.filename,
        content_type=item.content_type,
        size=item.size,
        lang=item.lang,
        level=item.level,
        note=item.note,
        origin=item.origin,
        created_at=item.created_at,
        updated_at=item.updated_at,
        applications=(
            await _applications(session, Application.cv_file_id, item.id) if applications else []
        ),
    )


@router.get("/files", response_model=list[CvFileOut])
async def list_files(session: SessionDep) -> list[CvFileOut]:
    """For the application dialog (spec 016 §8): newest first, without applications."""
    rows = await session.scalars(
        select(CvFile).order_by(CvFile.created_at.desc(), CvFile.id.desc())
    )
    return [await _file_out(session, f, applications=False) for f in rows]


@router.post("/files", response_model=CvFileOut, status_code=201)
async def upload_file(
    session: SessionDep,
    resumes: ResumesDep,
    file: Annotated[UploadFile, File()],
    name: Annotated[str | None, Form()] = None,
    lang: Annotated[str | None, Form()] = None,
    level: Annotated[str | None, Form()] = None,
) -> CvFileOut:
    """«Загрузить файл» in the library (spec 016 §4.2)."""

    async def chunks():
        while chunk := await file.read(64 * 1024):
            yield chunk

    try:
        item, _ = await library.add_file(
            session,
            resumes,
            file.filename or "resume",
            file.content_type or "application/octet-stream",
            chunks(),
            origin="upload",
            title=name,
            lang=lang or None,
            level=level or None,
        )
    except CvError as exc:
        raise http_error(exc) from exc
    except ApplicationError as exc:  # format, size
        raise HTTPException(exc.status, str(exc)) from exc
    return await _file_out(session, item)


@router.get("/files/{file_id}", response_model=CvFileOut)
async def get_file(session: SessionDep, file_id: int) -> CvFileOut:
    return await _file_out(session, await _lib(library.get_file(session, file_id)))


@router.patch("/files/{file_id}", response_model=CvFileOut)
async def patch_file(session: SessionDep, file_id: int, body: CvFilePatch) -> CvFileOut:
    fields = body.model_fields_set
    item = await _lib(
        library.update_file(
            session,
            file_id,
            name=body.name,
            note=body.note,
            **{k: getattr(body, k) or None for k in ("lang", "level") if k in fields},
        )
    )
    return await _file_out(session, item)


@router.delete("/files/{file_id}", status_code=204)
async def delete_file(
    session: SessionDep, resumes: ResumesDep, tasks: BackgroundTasks, file_id: int
) -> None:
    for path in await _lib(library.delete_file(session, file_id)):
        tasks.add_task(resumes.delete, path)


@router.get("/files/{file_id}/download")
async def download_file(
    session: SessionDep, resumes: ResumesDep, file_id: int, download: bool = True
) -> Response:
    item = await _lib(library.get_file(session, file_id))
    return _stored(resumes, item.path, item.content_type, item.filename, download)


# --- TeX documents (spec 020) --------------------------------------------------------------------


async def _document_out(
    session: AsyncSession, document: CvDocument, *, full: bool = True
) -> CvDocumentOut:
    async def ref(model: Any, item_id: int | None) -> CvVariantRef | None:
        item = await session.get(model, item_id) if item_id else None
        return CvVariantRef(id=item.id, name=item.name) if item else None

    vacancies = await _vacancy_refs(
        session, {document.vacancy_id} if document.vacancy_id else set()
    )
    out = CvDocumentOut(
        id=document.id,
        name=document.name,
        lang=document.lang,
        level=document.level,
        note=document.note,
        vacancy=vacancies.get(document.vacancy_id) if document.vacancy_id else None,
        source_variant=await ref(CvVariant, document.source_variant_id),
        source_snapshot=await ref(CvSnapshot, document.source_snapshot_id),
        skills=document.experience or {},
        build_ok=document.build_ok,
        build_pages=document.build_pages,
        build_error=document.build_error,
        version=document.version,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
    if full:
        snapshots = list(
            await session.scalars(
                select(CvSnapshot)
                .where(CvSnapshot.document_id == document.id)
                .order_by(CvSnapshot.created_at.desc())
            )
        )
        out.snapshots = [CvVariantRef(id=s.id, name=s.name) for s in snapshots]
        out.applications = await _applications_where(
            session, Application.cv_snapshot_id.in_([s.id for s in snapshots])
        )
        out.body = document.body
    return out


@router.get("/documents", response_model=list[CvDocumentOut])
async def list_documents(session: SessionDep) -> list[CvDocumentOut]:
    """For the application dialog and «Ранжировать по» (spec 020 §6): newest edits first."""
    rows = sorted(await documents.all_documents(session), key=lambda d: d.updated_at, reverse=True)
    return [await _document_out(session, d, full=False) for d in rows]


@router.post("/documents", response_model=CvDocumentOut, status_code=201)
async def create_document(
    session: SessionDep, resumes: ResumesDep, store: SkillStoreDep, body: CvDocumentCreate
) -> CvDocumentOut:
    document = await _lib(
        documents.create(
            session,
            resumes,
            store.load(),
            origin=body.origin,
            source_id=body.source_id,
            name=body.name,
            vacancy_id=body.vacancy_id,
        )
    )
    return await _document_out(session, document)


@router.post("/documents/upload", response_model=CvDocumentOut, status_code=201)
async def upload_document(
    session: SessionDep,
    file: Annotated[UploadFile, File()],
    vacancy_id: Annotated[int | None, Form()] = None,
) -> CvDocumentOut:
    content = await file.read(documents.MAX_UPLOAD_BYTES + 1)
    document = await _lib(
        documents.upload(session, file.filename or "", content, vacancy_id=vacancy_id)
    )
    return await _document_out(session, document)


@router.post("/documents/preview")
async def preview_document(body: CvDocumentPreview) -> Response:
    """A text (an unsaved one too) as its PDF, or the LaTeX error (spec 020 §4.1)."""
    pdf, cached = await _lib(documents.build(body.body))
    response = _file(pdf, "application/pdf", "preview.pdf", download=False)
    response.headers["X-Cv-Cache"] = "hit" if cached else "miss"
    return response


@router.get("/documents/{document_id}", response_model=CvDocumentOut)
async def get_document(session: SessionDep, document_id: int) -> CvDocumentOut:
    return await _document_out(session, await _lib(documents.get(session, document_id)))


@router.put("/documents/{document_id}", response_model=CvDocumentOut)
async def save_document(
    session: SessionDep, document_id: int, body: CvDocumentSave
) -> CvDocumentOut:
    document = await _lib(documents.save_body(session, document_id, body.body, body.version))
    return await _document_out(session, document)


@router.patch("/documents/{document_id}", response_model=CvDocumentOut)
async def patch_document(
    session: SessionDep, store: SkillStoreDep, document_id: int, body: CvDocumentPatch
) -> CvDocumentOut:
    fields = body.model_fields_set
    optional = {k: getattr(body, k) for k in ("lang", "level", "note", "vacancy_id") if k in fields}
    for k in ("lang", "level"):
        if k in optional:
            optional[k] = optional[k] or None
    document = await _lib(
        documents.update(
            session, document_id, store.load(), name=body.name, skills=body.skills, **optional
        )
    )
    return await _document_out(session, document)


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(session: SessionDep, document_id: int) -> None:
    await _lib(documents.delete(session, document_id))


@router.get("/documents/{document_id}/pdf")
async def document_pdf(session: SessionDep, document_id: int, download: bool = True) -> Response:
    document = await _lib(documents.get(session, document_id))
    pdf, cached = await _lib(documents.build(document.body))
    response = _file(pdf, "application/pdf", documents.pdf_name(document), download=download)
    response.headers["X-Cv-Cache"] = "hit" if cached else "miss"
    return response


@router.get("/documents/{document_id}/source")
async def document_source(session: SessionDep, document_id: int) -> Response:
    document = await _lib(documents.get(session, document_id))
    return _file(
        document.body, documents.SOURCE_TYPE, documents.source_name(document), download=True
    )
