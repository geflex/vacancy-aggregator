"""Resume templates (spec 010 §3)."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.model import clean
from vacancy_aggregator.cv.render import (
    DEFAULT_TEMPLATES,
    LAYOUT_FIELDS,
    OUTPUT_ENGINES,
    Engine,
    Output,
    Template,
    TemplateError,
    builtin_templates,
    check,
)
from vacancy_aggregator.db.models import CvTemplate

from .errors import CvError
from .variants import all_variants

# --- templates (spec 010 §3) ---------------------------------------------------------------------


# TODO: rename this
def _own(row: CvTemplate) -> Template:
    return Template(id=str(row.id), name=row.name, engine=row.engine, body=row.body)


# TODO: rename this
async def _template_row(session: AsyncSession, template_id: str) -> CvTemplate:
    row = await session.get(CvTemplate, int(template_id)) if template_id.isdigit() else None
    if row is None:
        raise CvError(404, "шаблон не найден")
    return row


async def list_templates(session: AsyncSession) -> list[Template]:
    rows = await session.scalars(select(CvTemplate).order_by(CvTemplate.name, CvTemplate.id))
    return [*builtin_templates().values(), *map(_own, rows)]


async def get_template(session: AsyncSession, template_id: str) -> Template:
    if template_id in builtin_templates():
        return builtin_templates()[template_id]
    return _own(await _template_row(session, template_id))


# TODO: rename this
async def template_for(session: AsyncSession, template_id: str, output: Output = "pdf") -> Template:
    """The variant's template of the output; a deleted one, or one of another output's engine,
    falls back to the output's built-in (LaTeX for the PDF)."""
    try:
        template = await get_template(session, template_id)
    except CvError:
        template = None
    if template is None or template.engine not in OUTPUT_ENGINES[output]:
        return builtin_templates()[DEFAULT_TEMPLATES[output]]
    return template


def _check_body(engine: Engine, body: str) -> None:
    try:
        check(engine, body)
    except TemplateError as exc:
        raise CvError(422, str(exc)) from exc


async def create_template(session: AsyncSession, name: str, copy_from: str) -> Template:
    if not name.strip():
        raise CvError(422, "название шаблона обязательно")
    source = await get_template(session, copy_from)
    row = CvTemplate(name=name.strip(), engine=source.engine, body=source.body)
    session.add(row)
    await session.flush()
    return _own(row)


async def update_template(
    session: AsyncSession, template_id: str, *, name: str | None, body: str | None
) -> Template:
    if template_id in builtin_templates():
        raise CvError(422, "встроенный шаблон не меняется — сделайте копию")
    row = await _template_row(session, template_id)
    if name is not None:
        if not name.strip():
            raise CvError(422, "название шаблона обязательно")
        row.name = name.strip()
    if body is not None:
        _check_body(row.engine, body)  # type: ignore[arg-type]
        row.body = body
    row.updated_at = func.now()
    await session.flush()
    return _own(row)


# TODO: rename this
def _with_template(overrides: dict[str, Any], old: str, new: str | None) -> dict[str, Any]:
    """Every layout field that chose template `old` (PDF, Markdown, TXT) chooses `new`."""
    layout = overrides.get("layout") or {}
    changed = {f: new for f in LAYOUT_FIELDS.values() if layout.get(f) == old}
    if not changed:
        return overrides
    return clean({**overrides, "layout": {**layout, **changed}})


async def delete_template(session: AsyncSession, template_id: str) -> None:
    """Variants that chose it move to the built-in template of the same engine."""
    if template_id in builtin_templates():
        raise CvError(422, "встроенный шаблон не удаляется")
    row = await _template_row(session, template_id)
    for variant in await all_variants(session):
        overrides = _with_template(variant.overrides, template_id, f"builtin:{row.engine}")
        if overrides != variant.overrides:
            variant.overrides = overrides
    await session.delete(row)
    await session.flush()
