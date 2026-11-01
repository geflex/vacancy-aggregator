"""Resumes: the profile, variants, preview, PDF and source, templates, skills, export
(spec 009 §11, spec 010 §8)."""

from datetime import date
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
from vacancy_aggregator.api.schemas import (
    CvProfileIn,
    CvProfileOut,
    CvTemplateCheck,
    CvTemplateCreate,
    CvTemplatePatch,
    CvVacancyRef,
    CvVariantCreate,
    CvVariantDetail,
    CvVariantOut,
    CvVariantPatch,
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
from vacancy_aggregator.db.models import CvVariant, Vacancy
from vacancy_aggregator.domain import cv as domain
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
        "has_extra_skills": bool(resolution.cv.extra_skills),
    }


async def _detail(session: AsyncSession, variant: CvVariant, registry: Registry) -> CvVariantDetail:
    _, _, resolution = await domain.resolve_variant(session, variant, registry)
    by_id = {v.id: v for v in await domain.all_variants(session)}
    chain = domain.chain_of(by_id.get(variant.id, variant), by_id)
    vacancies = await _vacancy_refs(session, {variant.vacancy_id} if variant.vacancy_id else set())
    return CvVariantDetail(
        **_summary(variant, resolution, vacancies),
        own=variant.overrides,
        inherited=domain.inherited(chain),
        resolution=resolution.model_dump(),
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
async def export(session: SessionDep) -> dict[str, Any]:
    return await domain.export_all(session)


@router.post("/import", status_code=204)
async def import_(session: SessionDep, body: dict[str, Any]) -> None:
    try:
        await domain.import_all(session, body)
    except CvError as exc:
        raise http_error(exc) from exc
