"""Resumes in the database: the profile, variants and their chains (spec 009 §4, §9)."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv import latex
from vacancy_aggregator.cv.cache import get_cache
from vacancy_aggregator.cv.match import (
    Experience,
    Match,
    match,
    profile_experience,
    variant_experience,
)
from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.pdf import get_renderer, page_count
from vacancy_aggregator.cv.refs import rename_in_overrides, rename_in_profile
from vacancy_aggregator.cv.render import (
    DEFAULT_TEMPLATES,
    ENGINES,
    LAYOUT_FIELDS,
    OUTPUT_ENGINES,
    SOURCE_TYPES,
    Engine,
    Output,
    Template,
    TemplateError,
    builtin_templates,
    check,
    render,
)
from vacancy_aggregator.cv.resolve import Issue, Resolution, resolve
from vacancy_aggregator.db.models import CvProfile, CvTemplate, CvVariant, Vacancy, VacancyGroup
from vacancy_aggregator.skills.registry import Registry


class CvError(Exception):
    """`status` is the HTTP status for the API; `errors` — validation details."""

    def __init__(self, status: int, message: str, errors: list[str] | None = None) -> None:
        self.status = status
        self.errors = errors or []
        super().__init__(message)


def _validation(what: str, exc: ValidationError) -> CvError:
    errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    return CvError(422, f"{what}: ошибки валидации", errors)


def parse_profile(document: dict[str, Any]) -> Profile:
    try:
        return Profile.model_validate(document)
    except ValidationError as exc:
        raise _validation("профиль", exc) from exc


def clean_overrides(overrides: dict[str, Any]) -> dict[str, Any]:
    try:
        return clean(overrides)
    except ValidationError as exc:
        raise _validation("переопределения", exc) from exc


# --- profile -------------------------------------------------------------------------------------


async def get_profile(session: AsyncSession) -> CvProfile:
    """The profile row; an empty profile is created on first read (no personal data in git)."""
    row = await session.get(CvProfile, 1)
    if row is None:
        await session.execute(
            insert(CvProfile)
            .values(id=1, document=Profile().model_dump(mode="json"))
            .on_conflict_do_nothing()
        )
        row = await session.get(CvProfile, 1)
    assert row is not None
    return row


async def save_profile(
    session: AsyncSession, document: dict[str, Any], version: int | None
) -> CvProfile:
    profile = parse_profile(document)
    row = await get_profile(session)
    if version is not None and version != row.version:
        raise CvError(409, "профиль изменился после открытия страницы")
    row.document = profile.model_dump(mode="json")
    row.version += 1
    row.updated_at = func.now()
    await session.flush()
    await session.refresh(row)
    return row


# --- variants ------------------------------------------------------------------------------------


async def get_variant(session: AsyncSession, variant_id: int) -> CvVariant:
    variant = await session.get(CvVariant, variant_id)
    if variant is None:
        raise CvError(404, "вариант резюме не найден")
    return variant


async def all_variants(session: AsyncSession) -> list[CvVariant]:
    return list(await session.scalars(select(CvVariant).order_by(CvVariant.id)))


def chain_of(variant: CvVariant, by_id: dict[int, CvVariant]) -> list[CvVariant]:
    """Root first, the variant last."""
    out = [variant]
    while out[-1].parent_id is not None:
        parent = by_id.get(out[-1].parent_id)
        if parent is None or parent in out:
            break
        out.append(parent)
    return out[::-1]


def inherited(chain: list[CvVariant]) -> dict[str, Any]:
    """What the variant inherits: the merged overrides of its ancestors."""
    return merge(*(v.overrides for v in chain[:-1]))


async def _check_parent(session: AsyncSession, variant_id: int | None, parent_id: int) -> None:
    by_id = {v.id: v for v in await all_variants(session)}
    if parent_id not in by_id:
        raise CvError(422, "родительский вариант не найден")
    if variant_id is not None and any(
        v.id == variant_id for v in chain_of(by_id[parent_id], by_id)
    ):
        raise CvError(422, "цикл наследования: родитель — наследник этого варианта")


async def _check_vacancy(session: AsyncSession, vacancy_id: int) -> None:
    if await session.get(Vacancy, vacancy_id) is None:
        raise CvError(422, "вакансия не найдена")


async def create_variant(
    session: AsyncSession,
    name: str,
    *,
    parent_id: int | None = None,
    vacancy_id: int | None = None,
    overrides: dict[str, Any] | None = None,
) -> CvVariant:
    if not name.strip():
        raise CvError(422, "название варианта обязательно")
    if parent_id is not None:
        await _check_parent(session, None, parent_id)
    if vacancy_id is not None:
        await _check_vacancy(session, vacancy_id)
    variant = CvVariant(
        name=name.strip(),
        parent_id=parent_id,
        vacancy_id=vacancy_id,
        overrides=clean_overrides(overrides or {}),
    )
    session.add(variant)
    await session.flush()
    await session.refresh(variant)
    return variant


_UNSET: Any = object()


async def update_variant(
    session: AsyncSession,
    variant_id: int,
    *,
    name: str | None = None,
    parent_id: int | None = _UNSET,
    vacancy_id: int | None = _UNSET,
    overrides: dict[str, Any] | None = None,
    detach: bool = False,
) -> CvVariant:
    variant = await get_variant(session, variant_id)
    if name is not None:
        if not name.strip():
            raise CvError(422, "название варианта обязательно")
        variant.name = name.strip()
    if overrides is not None:
        variant.overrides = clean_overrides(overrides)
    if detach:  # everything inherited becomes the variant's own (spec §4.1)
        by_id = {v.id: v for v in await all_variants(session)}
        variant.overrides = clean(merge(*(v.overrides for v in chain_of(variant, by_id))))
        variant.parent_id = None
    elif parent_id is not _UNSET and parent_id != variant.parent_id:
        if parent_id is not None:
            await _check_parent(session, variant.id, parent_id)
        variant.parent_id = parent_id
    if vacancy_id is not _UNSET:
        if vacancy_id is not None:
            await _check_vacancy(session, vacancy_id)
        variant.vacancy_id = vacancy_id
    variant.updated_at = func.now()
    await session.flush()
    await session.refresh(variant)
    return variant


async def delete_variant(session: AsyncSession, variant_id: int) -> None:
    """Children are flattened: what they inherited from the variant becomes their own and their
    parent is the variant's parent, so their resumes do not change (spec §4.1)."""
    variant = await get_variant(session, variant_id)
    children = await session.scalars(select(CvVariant).where(CvVariant.parent_id == variant.id))
    for child in children:
        child.overrides = clean(merge(variant.overrides, child.overrides))
        child.parent_id = variant.parent_id
        child.updated_at = func.now()
    await session.flush()
    await session.delete(variant)
    await session.flush()


async def resolve_variant(
    session: AsyncSession, variant: CvVariant, registry: Registry, today: date | None = None
) -> tuple[Profile, dict[str, Any], Resolution]:
    """The profile, the merged overrides of the chain and the resolved resume."""
    profile = Profile.model_validate((await get_profile(session)).document)
    by_id = {v.id: v for v in await all_variants(session)}
    merged = merge(*(v.overrides for v in chain_of(by_id.get(variant.id, variant), by_id)))
    return profile, merged, resolve(profile, merged, registry, today or date.today())


async def ranking_experience(
    session: AsyncSession, registry: Registry, variant_id: int | None = None
) -> Experience:
    """«My skills» to rank vacancies by (spec 011 §6.1): a variant's, if it is still there, or
    the profile's."""
    today = date.today()
    variant = await session.get(CvVariant, variant_id) if variant_id is not None else None
    if variant is None:
        profile = Profile.model_validate((await get_profile(session)).document)
        return profile_experience(profile, registry, today)
    profile, _, resolution = await resolve_variant(session, variant, registry, today)
    return variant_experience(profile, resolution, registry, today)


async def position_skills(session: AsyncSession, vacancy: Vacancy) -> Any:
    """The `skills` of the vacancy's position — what the feed scores (spec 011 §6.2, §6.6)."""
    group = await session.get(VacancyGroup, vacancy.group_id)
    return (group.merged or {}).get("skills") if group is not None else None


@dataclass
class CvMatches:
    profile: Match | None
    variants: dict[int, Match | None]  # variant id → its match


async def cv_matches(session: AsyncSession, registry: Registry, skills: Any) -> CvMatches:
    """The profile and every variant against a vacancy's skills (spec 011 §6.6): the same
    score the feed shows when ranked by each of them. No experience — no score, as in the feed."""
    today = date.today()
    profile = Profile.model_validate((await get_profile(session)).document)

    def score(mine: Experience) -> Match | None:
        return match(skills, mine, registry) if mine else None

    variants = await all_variants(session)
    by_id = {v.id: v for v in variants}
    out: dict[int, Match | None] = {}
    for variant in variants:
        merged = merge(*(v.overrides for v in chain_of(variant, by_id)))
        resolution = resolve(profile, merged, registry, today)
        out[variant.id] = score(variant_experience(profile, resolution, registry, today))
    return CvMatches(profile=score(profile_experience(profile, registry, today)), variants=out)


# --- templates (spec 010 §3) ---------------------------------------------------------------------


def _own(row: CvTemplate) -> Template:
    return Template(id=str(row.id), name=row.name, engine=row.engine, body=row.body)  # type: ignore[arg-type]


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


async def build(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    *,
    pdf: bool = True,
    strict: bool = True,
    template: Template | None = None,
) -> Built:
    """Template/LaTeX errors refuse it (422 with `errors`), and so do resolution errors unless
    not `strict` (the preview shows the resume with its errors listed next to it)."""
    _, _, resolution = await resolve_variant(session, variant, registry)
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


async def build_text(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    output: Output,
    template: Template | None = None,
) -> str:
    """The variant as Markdown or plain text (spec 010 §4.1): built even with resolution errors
    (like the preview); a template error refuses it."""
    _, _, resolution = await resolve_variant(session, variant, registry)
    cv = resolution.cv
    field = LAYOUT_FIELDS[output]
    template = template or await template_for(session, getattr(cv.layout, field), output)
    if template.engine not in OUTPUT_ENGINES[output]:
        raise CvError(422, f"шаблон не для {output}")
    try:
        return render(cv, template)
    except TemplateError as exc:
        raise CvError(422, str(exc)) from exc


# --- skills, export -----------------------------------------------------------------------------


async def rename_skill(session: AsyncSession, old: str, new: str) -> None:
    """A registry skill was renamed: its references in the profile and variants follow."""
    row = await get_profile(session)
    document = rename_in_profile(row.document, old, new)
    if document != row.document:
        row.document = document
        row.version += 1
    for variant in await all_variants(session):
        overrides = rename_in_overrides(variant.overrides, old, new)
        if overrides != variant.overrides:
            variant.overrides = overrides
    await session.flush()


async def export_all(session: AsyncSession) -> dict[str, Any]:
    return {
        "profile": (await get_profile(session)).document,
        "variants": [
            {
                "id": v.id,
                "name": v.name,
                "parent_id": v.parent_id,
                "vacancy_id": v.vacancy_id,
                "overrides": v.overrides,
            }
            for v in await all_variants(session)
        ],
        "templates": [
            t.model_dump(exclude={"builtin"})
            for t in await list_templates(session)
            if not t.builtin
        ],
    }


async def import_all(session: AsyncSession, data: dict[str, Any]) -> dict[Any, int]:
    """Replaces the profile, every variant and own template; ids are reassigned, parents and
    chosen templates follow; a vacancy that does not exist here is dropped. Snapshots in
    applications stay (their link is reset). Returns exported variant id → new id."""
    profile = parse_profile(data.get("profile") or {})
    variants = data.get("variants") or []
    templates = data.get("templates") or []
    for t in templates:
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            raise CvError(422, "импорт: у шаблона нет названия")
        if t.get("engine") not in ENGINES:
            raise CvError(422, f"импорт: неизвестный движок шаблона «{t['name']}»")
        _check_body(t["engine"], str(t.get("body") or ""))
    known = {v.get("id") for v in variants}
    for v in variants:
        if not isinstance(v, dict) or not str(v.get("name") or "").strip():
            raise CvError(422, "импорт: у варианта нет названия")
        if v.get("parent_id") is not None and v["parent_id"] not in known:
            raise CvError(
                422, f"импорт: родитель {v['parent_id']} варианта «{v['name']}» не найден"
            )
        clean_overrides(v.get("overrides") or {})

    row = await get_profile(session)
    row.document = profile.model_dump(mode="json")
    row.version += 1
    await session.execute(update(CvVariant).values(parent_id=None))
    for old in await all_variants(session):
        await session.delete(old)
    await session.execute(delete(CvTemplate))
    await session.flush()

    template_ids: dict[str, str] = {}
    for t in templates:
        created_template = CvTemplate(
            name=str(t["name"]).strip(), engine=t["engine"], body=t["body"]
        )
        session.add(created_template)
        await session.flush()
        template_ids[str(t.get("id"))] = str(created_template.id)

    def overrides_of(v: dict[str, Any]) -> dict[str, Any]:
        overrides = clean(v.get("overrides") or {})
        layout = overrides.get("layout") or {}
        moved = {
            f: template_ids[layout[f]]
            for f in LAYOUT_FIELDS.values()
            if layout.get(f) in template_ids
        }
        if moved:  # in one pass: a new id may equal another exported one
            overrides = clean({**overrides, "layout": {**layout, **moved}})
        return overrides

    vacancy_ids = {v["vacancy_id"] for v in variants if isinstance(v.get("vacancy_id"), int)}
    existing = (
        set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(vacancy_ids))))
        if vacancy_ids
        else set()
    )
    new_ids: dict[Any, int] = {}
    pending = list(variants)
    while pending:  # parents first
        ready = [v for v in pending if v.get("parent_id") is None or v["parent_id"] in new_ids]
        if not ready:
            raise CvError(422, "импорт: цикл наследования вариантов")
        for v in ready:
            created = CvVariant(
                name=str(v["name"]).strip(),
                parent_id=new_ids.get(v.get("parent_id")),
                vacancy_id=v.get("vacancy_id") if v.get("vacancy_id") in existing else None,
                overrides=overrides_of(v),
            )
            session.add(created)
            await session.flush()
            new_ids[v.get("id")] = created.id
            pending.remove(v)
    return new_ids
