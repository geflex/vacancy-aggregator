"""TeX documents (spec 020)."""

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from vacancy_aggregator.api.deps import (
    ResumesDep,
    SessionDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.routes.cv._common import _vacancy_refs, specialization_change
from vacancy_aggregator.api.routes.cv.library import _applications, _lib
from vacancy_aggregator.api.routes.cv.variants import _file
from vacancy_aggregator.api.schemas import (
    CvDocumentCreate,
    CvDocumentOut,
    CvDocumentPatch,
    CvDocumentPreview,
    CvDocumentSave,
    CvVariantRef,
)
from vacancy_aggregator.db.models import CvDocument, CvSnapshot, CvVariant
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_documents as documents
from vacancy_aggregator.domain import cv_library as library

router = APIRouter(prefix="/cv", tags=["cv"])


# --- TeX documents (spec 020) --------------------------------------------------------------------


async def _document_out(
    session: SessionDep, document: CvDocument, *, full: bool = True
) -> CvDocumentOut:
    def ref(item: CvVariant | CvSnapshot | None) -> CvVariantRef | None:
        return CvVariantRef(id=item.id, name=item.name) if item else None

    vacancies = await _vacancy_refs(
        session, {document.vacancy_id} if document.vacancy_id else set()
    )
    out = CvDocumentOut(
        id=document.id,
        name=document.name,
        specializations=document.specializations,
        lang=document.lang,
        note=document.note,
        vacancy=vacancies.get(document.vacancy_id) if document.vacancy_id else None,
        source_variant=ref(await domain.find_variant(session, document.source_variant_id)),
        source_snapshot=ref(await library.find_snapshot(session, document.source_snapshot_id)),
        skills=document.experience or {},
        build_ok=document.build_ok,
        build_pages=document.build_pages,
        build_error=document.build_error,
        version=document.version,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
    if full:
        snapshots = await documents.snapshots_of(session, document.id)
        out.snapshots = [CvVariantRef(id=s.id, name=s.name) for s in snapshots]
        out.applications = _applications(
            await library.snapshots_applications(session, [s.id for s in snapshots])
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
    session: SessionDep,
    store: SkillStoreDep,
    document_id: int,
    specializations: SpecializationStoreDep,
    body: CvDocumentPatch,
) -> CvDocumentOut:
    fields = body.model_fields_set
    optional = {k: getattr(body, k) for k in ("lang", "note", "vacancy_id") if k in fields}
    if "lang" in optional:
        optional["lang"] = optional["lang"] or None
    document = await _lib(
        documents.update(
            session,
            document_id,
            store.load(),
            name=body.name,
            skills=body.skills,
            **optional,
            specializations=specialization_change(body, specializations),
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
