"""Resume variants: CRUD, preview, PDF, source, text (spec 009, 010)."""

from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep, SpecializationStoreDep
from vacancy_aggregator.api.routes.cv._common import (
    _cv_variant_out,
    _detail,
    _vacancy_refs,
    _variant,
    http_error,
    specialization_change,
)
from vacancy_aggregator.api.schemas import (
    CvVariantCreate,
    CvVariantDetail,
    CvVariantOut,
    CvVariantPatch,
)
from vacancy_aggregator.cv.model import Lang
from vacancy_aggregator.cv.render import (
    OUTPUT_ENGINES,
    SOURCE_TYPES,
    Output,
    Template,
)
from vacancy_aggregator.db.models import CvVariant
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain import cv_library
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.skills import Registry

router = APIRouter(prefix="/cv", tags=["cv"])


# --- variants ------------------------------------------------------------------------------------


@router.get("/variants", response_model=list[CvVariantOut])
async def list_variants(session: SessionDep, store: SkillStoreDep) -> list[CvVariantOut]:
    variants = await domain.all_variants(session)
    vacancies = await _vacancy_refs(session, {v.vacancy_id for v in variants if v.vacancy_id})
    registry = store.load()
    out = []
    external_cvs = await cv_library.list_external_cvs(session)
    ext_cvs_by_variant = cv_library.group_external_cvs(external_cvs, lambda cv: cv.variant_id)
    for variant in variants:
        _, _, resolution = await domain.resolve_variant(session, variant, registry)
        out.append(
            CvVariantOut(
                **_cv_variant_out(
                    variant,
                    resolution,
                    vacancies,
                    external_cvs=ext_cvs_by_variant.get(variant.id, []),
                )
            )
        )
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
    session: SessionDep,
    store: SkillStoreDep,
    variant_id: int,
    specializations: SpecializationStoreDep,
    body: CvVariantPatch,
) -> CvVariantDetail:
    fields = body.model_fields_set
    try:
        variant = await domain.update_variant(
            session,
            variant_id,
            name=body.name,
            overrides=body.overrides,
            detach=body.detach,
            specializations=specialization_change(body, specializations),
            note=body.note,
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
    session: SessionDep,
    variant: CvVariant,
    registry: Registry,
    *,
    pdf: bool,
    strict: bool = True,
    template: Template | None = None,
    lang: Lang | None = None,
) -> domain.Built:
    try:
        return await domain.build(
            session, variant, registry, pdf=pdf, strict=strict, template=template, lang=lang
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
async def preview(
    session: SessionDep,
    store: SkillStoreDep,
    variant_id: int,
    lang: Lang | None = None,
) -> Response:
    """Shown even with errors in the resume: they are listed next to it. `lang` — in the other
    language than the variant's (spec 033 §5.2)."""
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=False, strict=False, lang=lang)
    if built.engine == "latex":
        built = await _build(session, variant, store.load(), pdf=True, strict=False, lang=lang)
    return _preview(built)


@router.get("/variants/{variant_id}/pdf")
async def pdf(
    session: SessionDep,
    store: SkillStoreDep,
    variant_id: int,
    download: bool = True,
    lang: Lang | None = None,
) -> Response:
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=True, lang=lang)
    response = _file(built.pdf, "application/pdf", built.pdf_name, download=download)
    response.headers["X-Cv-Warnings"] = _warnings(built)
    response.headers["X-Cv-Cache"] = "hit" if built.cached else "miss"
    return response


@router.get("/variants/{variant_id}/base/pdf")
async def base_pdf(
    session: SessionDep,
    store: SkillStoreDep,
    variant_id: int,
    download: bool = True,
) -> Response:
    """The PDF of the variant's base, without its own overrides (spec 032 §4, §5)."""
    variant = await _variant(session, variant_id)
    base = await (await domain.Bases(session).load()).of(variant)
    built = await domain.build_from_base(
        session, base.profile, base.inherited, store.load(), pdf=True, strict=False
    )
    response = _file(built.pdf, "application/pdf", built.pdf_name, download=download)
    response.headers["X-Cv-Warnings"] = _warnings(built)
    return response


@router.get("/variants/{variant_id}/source")
async def source(
    session: SessionDep,
    store: SkillStoreDep,
    variant_id: int,
    download: bool = True,
    lang: Lang | None = None,
) -> Response:
    """The `.tex` or `.html` the PDF is built from (spec 010 §4); `download=false` shows it in
    the browser as text (spec 009 §10) — a `.tex` would be saved, an `.html` rendered."""
    variant = await _variant(session, variant_id)
    built = await _build(session, variant, store.load(), pdf=False, lang=lang)
    media_type = built.source_type if download else "text/plain; charset=utf-8"
    return _file(built.source, media_type, built.source_name, download=download)


async def _text(
    session: SessionDep,
    variant: CvVariant,
    registry: Registry,
    output: Output,
    template: Template | None = None,
    lang: Lang | None = None,
) -> Response:
    try:
        text = await domain.build_text(session, variant, registry, output, template, lang)
    except CvError as exc:
        raise http_error(exc) from exc
    _, content_type = SOURCE_TYPES[OUTPUT_ENGINES[output][0]]
    return Response(text, media_type=f"{content_type}; charset=utf-8")


@router.get("/variants/{variant_id}/markdown")
async def markdown(
    session: SessionDep, store: SkillStoreDep, variant_id: int, lang: Lang | None = None
) -> Response:
    """The resume through its Markdown template (spec 010 §4.1); shown even with errors."""
    return await _text(
        session, await _variant(session, variant_id), store.load(), "markdown", lang=lang
    )


@router.get("/variants/{variant_id}/text")
async def text(
    session: SessionDep, store: SkillStoreDep, variant_id: int, lang: Lang | None = None
) -> Response:
    """The resume through its TXT template (spec 010 §4.1); shown even with errors."""
    return await _text(
        session, await _variant(session, variant_id), store.load(), "text", lang=lang
    )
