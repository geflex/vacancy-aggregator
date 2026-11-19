"""Building a resume: PDF, source, text (spec 009 §5; 010; 011 §2)."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv import latex
from vacancy_aggregator.cv.cache import get_cache
from vacancy_aggregator.cv.model import Lang, Profile
from vacancy_aggregator.cv.pdf import get_renderer, page_count
from vacancy_aggregator.cv.render import (
    LAYOUT_FIELDS,
    OUTPUT_ENGINES,
    SOURCE_TYPES,
    Engine,
    Output,
    Template,
    TemplateError,
    render,
)
from vacancy_aggregator.cv.resolve import Issue, Resolution, resolve
from vacancy_aggregator.db.models import CvVariant
from vacancy_aggregator.skills.registry import Registry

from .errors import CvError
from .templates import template_for
from .variants import resolve_variant

# --- building ------------------------------------------------------------------------------------


@dataclass
class Built:
    """A resume built through its template: the source and, unless only the source was asked,
    the PDF (spec 010 §2, §4)."""

    engine: Engine
    source: str
    source_name: str
    source_type: str
    pdf_name: str
    issues: list[Issue]
    pdf: bytes = b""
    cached: bool = False  # the PDF came from the cache (spec 011 §2)


def _base_name(pdf_name: str) -> str:
    return pdf_name.removesuffix(".pdf")


async def build_resolution(
    session: AsyncSession,
    resolution: Resolution,
    *,
    pdf: bool = True,
    strict: bool = True,
    template: Template | None = None,
) -> Built:
    """A resolved resume through its template (spec 010 §2, §4). Template/LaTeX errors refuse it
    (422 with `errors`), and so do resolution errors unless not `strict` (the preview shows the
    resume with its errors listed next to it)."""
    if strict and resolution.errors:
        raise CvError(
            422, "в резюме есть ошибки — PDF не собран", [i.message for i in resolution.errors]
        )
    cv = resolution.cv
    template = template or await template_for(session, cv.layout.template)
    if template.engine not in OUTPUT_ENGINES["pdf"]:
        raise CvError(422, "шаблон не для PDF")
    try:
        source = render(cv, template)
    except TemplateError as exc:
        raise CvError(422, str(exc)) from exc
    suffix, content_type = SOURCE_TYPES[template.engine]
    built = Built(
        engine=template.engine,
        source=source,
        source_name=_base_name(cv.layout.filename) + suffix,
        source_type=content_type,
        pdf_name=cv.layout.filename,
        issues=list(resolution.issues),
    )
    if not pdf:
        return built

    async def build_pdf() -> bytes:
        if template.engine == "html":
            return await get_renderer().render(source)
        try:
            return await latex.build(source)
        except latex.LatexError as exc:
            raise CvError(422, str(exc), [exc.log] if exc.log else []) from exc

    built.pdf, built.cached = await get_cache().get_or_build(template.engine, source, build_pdf)
    limit = cv.layout.max_pages
    if limit is not None and (pages := page_count(built.pdf)) > limit:
        built.issues.append(
            Issue(severity="warning", ref="layout", message=f"страниц: {pages}, больше {limit}")
        )
    return built


async def build(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    *,
    pdf: bool = True,
    strict: bool = True,
    template: Template | None = None,
    lang: Lang | None = None,
) -> Built:
    """A variant's resume. `lang` builds it in another language than the variant's
    (spec 033 §4, §5)."""
    _, _, resolution = await resolve_variant(session, variant, registry, lang=lang)
    return await build_resolution(session, resolution, pdf=pdf, strict=strict, template=template)


async def build_from_base(
    session: AsyncSession,
    profile: Profile,
    merged: dict[str, Any],
    registry: Registry,
    *,
    pdf: bool = True,
    strict: bool = True,
    template: Template | None = None,
    lang: Lang | None = None,
) -> Built:
    """A resume from a stored base — a profile version and merged overrides (spec 033 §8)."""
    resolution = resolve(profile, merged, registry, date.today(), lang=lang)
    return await build_resolution(session, resolution, pdf=pdf, strict=strict, template=template)


async def build_text_resolution(
    session: AsyncSession,
    resolution: Resolution,
    output: Output,
    template: Template | None = None,
) -> str:
    """A resolved resume as Markdown or plain text (spec 010 §4.1): built even with resolution
    errors (like the preview); a template error refuses it. Projects are always shown — the
    per-company `show_projects` is a PDF setting (§4.1)."""
    cv = resolution.cv
    field = LAYOUT_FIELDS[output]
    template = template or await template_for(session, getattr(cv.layout, field), output)
    if template.engine not in OUTPUT_ENGINES[output]:
        raise CvError(422, f"шаблон не для {output}")
    try:
        return render(cv, template)
    except TemplateError as exc:
        raise CvError(422, str(exc)) from exc


async def build_text(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    output: Output,
    template: Template | None = None,
    lang: Lang | None = None,
) -> str:
    """A variant as Markdown or plain text. `lang` — in another language (spec 033 §5)."""
    _, _, resolution = await resolve_variant(
        session, variant, registry, show_projects=True, lang=lang
    )
    return await build_text_resolution(session, resolution, output, template)


async def build_text_from_base(
    session: AsyncSession,
    profile: Profile,
    merged: dict[str, Any],
    registry: Registry,
    output: Output,
    template: Template | None = None,
    lang: Lang | None = None,
) -> str:
    """A stored base as Markdown or plain text (spec 033 §8)."""
    resolution = resolve(profile, merged, registry, date.today(), show_projects=True, lang=lang)
    return await build_text_resolution(session, resolution, output, template)
