"""Resume templates (spec 010 §3) and a variant's vacancy skills."""

from fastapi import APIRouter
from fastapi.responses import Response

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep
from vacancy_aggregator.api.routes.cv._common import _variant, http_error
from vacancy_aggregator.api.routes.cv.variants import _build, _preview, _text
from vacancy_aggregator.api.schemas import (
    CvTemplateCheck,
    CvTemplateCreate,
    CvTemplatePatch,
)
from vacancy_aggregator.cv.render import (
    Template,
    output_of,
)
from vacancy_aggregator.cv.skills import VacancySkill, vacancy_skills
from vacancy_aggregator.domain import cv as domain
from vacancy_aggregator.domain.cv import CvError

router = APIRouter(prefix="/cv", tags=["cv"])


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
    vacancy = await domain.find_vacancy(session, variant.vacancy_id)
    if vacancy is None:
        return []
    registry = store.load()
    profile, merged, resolution = await domain.resolve_variant(session, variant, registry)
    skills = await domain.position_skills(session, vacancy)
    if not isinstance(skills, list):
        return []
    names = [k.get("name") if isinstance(k, dict) else k for k in skills]
    return vacancy_skills(
        [str(n) for n in names if n],
        profile=profile,
        overrides=merged,
        resolution=resolution,
        registry=registry,
    )
