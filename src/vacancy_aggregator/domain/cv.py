"""Resumes in the database: the profile and its versions, variants and their chains
(spec 009 §4, §9; 017)."""

import contextlib
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.cv import latex
from vacancy_aggregator.cv.cache import get_cache
from vacancy_aggregator.cv.legacy import (
    overrides_are_legacy,
    profile_is_legacy,
    registry_categories,
    upgrade_profile,
)
from vacancy_aggregator.cv.match import (
    Experience,
    Match,
    match,
    profile_experience,
    variant_experience,
)
from vacancy_aggregator.cv.model import LEVELS, Profile, clean, merge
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
from vacancy_aggregator.db.models import (
    CvDocument,
    CvProfile,
    CvProfileVersion,
    CvSnapshot,
    CvTemplate,
    CvVariant,
    Vacancy,
    VacancyGroup,
)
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
    await new_version(session, row)
    await session.refresh(row)
    return row


KEEP_VERSIONS = 200  # besides the referenced ones (spec 017 §3, 024 §5)


def document_hash(document: dict[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def ensure_version(session: AsyncSession, row: CvProfile | None = None) -> CvProfileVersion:
    """The latest version if it holds the current document, else a new one. Only the latest
    counts: going back to an earlier document is a new version (spec 024 §3)."""
    row = row or await get_profile(session)
    digest = document_hash(row.document)
    latest = await session.scalar(
        select(CvProfileVersion).order_by(CvProfileVersion.id.desc()).limit(1)
    )
    if latest is not None and latest.document_hash == digest:
        return latest
    version = CvProfileVersion(number=row.version, document=row.document, document_hash=digest)
    session.add(version)
    await session.flush()
    return version


async def new_version(session: AsyncSession, row: CvProfile | None = None) -> CvProfileVersion:
    """After the profile changed: its version, and the old unreferenced ones beyond the last
    `KEEP_VERSIONS` go (spec 017 §3)."""
    version = await ensure_version(session, row)
    referenced = (
        select(CvSnapshot.profile_version_id)
        .where(CvSnapshot.profile_version_id.is_not(None))
        .union(
            select(CvVariant.profile_version_id).where(CvVariant.profile_version_id.is_not(None))
        )
    )
    recent = select(CvProfileVersion.id).order_by(CvProfileVersion.id.desc()).limit(KEEP_VERSIONS)
    await session.execute(
        delete(CvProfileVersion).where(
            CvProfileVersion.id.not_in(referenced),
            CvProfileVersion.id.not_in(recent.scalar_subquery()),
            CvProfileVersion.id != version.id,
        )
    )
    await session.flush()
    return version


async def get_version(session: AsyncSession, version_id: int) -> CvProfileVersion:
    version = await session.get(CvProfileVersion, version_id)
    if version is None:
        raise CvError(404, "версия профиля не найдена")
    return version


# --- variants ------------------------------------------------------------------------------------


async def get_variant(session: AsyncSession, variant_id: int) -> CvVariant:
    variant = await session.get(CvVariant, variant_id)
    if variant is None:
        raise CvError(404, "вариант резюме не найден")
    return variant


async def find_variant(session: AsyncSession, variant_id: int | None) -> CvVariant | None:
    return await session.get(CvVariant, variant_id) if variant_id else None


async def find_vacancy(session: AsyncSession, vacancy_id: int | None) -> Vacancy | None:
    return await session.get(Vacancy, vacancy_id) if vacancy_id else None


async def vacancies_by_ids(session: AsyncSession, ids: set[int]) -> list[Vacancy]:
    if not ids:
        return []
    return list(await session.scalars(select(Vacancy).where(Vacancy.id.in_(ids))))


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


@dataclass
class Base:
    """What a variant is built on (spec 017 §5): the profile document — of a pinned version or
    the current one — and the layers of overrides, the snapshot's base first, the variant last."""

    profile: Profile
    version: CvProfileVersion | None  # pinned
    layers: list[dict[str, Any]]
    root: CvVariant
    snapshot: CvSnapshot | None  # the root's snapshot parent

    @property
    def merged(self) -> dict[str, Any]:
        return merge(*self.layers)

    @property
    def inherited(self) -> dict[str, Any]:
        return merge(*self.layers[:-1])


@dataclass
class Bases:
    """Resolves bases of many variants with one load of the variants and the profile."""

    session: AsyncSession
    by_id: dict[int, CvVariant] = field(default_factory=dict)
    current: Profile | None = None
    _profiles: dict[int, Profile] = field(default_factory=dict)

    async def load(self) -> "Bases":
        self.by_id = {v.id: v for v in await all_variants(self.session)}
        self.current = Profile.model_validate((await get_profile(self.session)).document)
        return self

    async def of(self, variant: CvVariant) -> Base:
        if self.current is None:
            await self.load()
        assert self.current is not None
        chain = chain_of(self.by_id.get(variant.id, variant), self.by_id)
        root = chain[0]
        layers = [v.overrides for v in chain]
        snapshot = None
        if root.parent_snapshot_id is not None:
            snapshot = await self.session.get(CvSnapshot, root.parent_snapshot_id)
            if snapshot is not None and snapshot.overrides:
                layers.insert(0, snapshot.overrides)
        version = None
        profile = self.current
        if root.profile_version_id is not None:
            version = await self.session.get(CvProfileVersion, root.profile_version_id)
            if version is not None:
                if version.id not in self._profiles:
                    self._profiles[version.id] = Profile.model_validate(version.document)
                profile = self._profiles[version.id]
        return Base(profile=profile, version=version, layers=layers, root=root, snapshot=snapshot)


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
    if detach:  # everything inherited becomes the variant's own (spec §4.1); a pin stays
        base = await (await Bases(session).load()).of(variant)
        variant.overrides = clean(base.merged)
        variant.parent_id = None
        variant.parent_snapshot_id = None
        variant.profile_version_id = base.version.id if base.version else None
    elif parent_id is not _UNSET and (
        parent_id != variant.parent_id
        or variant.parent_snapshot_id is not None
        or variant.profile_version_id is not None
    ):  # a new parent is a new base: the snapshot and the pin go (spec 017 §5.3)
        if parent_id is not None:
            await _check_parent(session, variant.id, parent_id)
        variant.parent_id = parent_id
        variant.parent_snapshot_id = None
        variant.profile_version_id = None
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
        if variant.parent_id is None:  # the child becomes a root on the same base (spec 017)
            child.parent_snapshot_id = variant.parent_snapshot_id
            child.profile_version_id = variant.profile_version_id
        child.updated_at = func.now()
    await session.flush()
    await session.delete(variant)
    await session.flush()


async def resolve_variant(
    session: AsyncSession,
    variant: CvVariant,
    registry: Registry,
    today: date | None = None,
    bases: Bases | None = None,
) -> tuple[Profile, dict[str, Any], Resolution]:
    """The profile it is built on, the merged overrides and the resolved resume."""
    base = await (bases or Bases(session)).of(variant)
    merged = base.merged
    return base.profile, merged, resolve(base.profile, merged, registry, today or date.today())


async def ranking_experience(
    session: AsyncSession,
    registry: Registry,
    variant_id: int | None = None,
    document_id: int | None = None,
) -> Experience:
    """«My skills» to rank vacancies by (spec 011 §6.1): a TeX document's (spec 020 §5.1) or a
    variant's, if it is still there, or the profile's."""
    today = date.today()
    if document_id is not None:
        from vacancy_aggregator.domain import cv_documents

        document = await session.get(CvDocument, document_id)
        if document is not None:
            return cv_documents.experience(document, registry)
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
    documents: dict[int, Match | None] = field(default_factory=dict)  # spec 020 §5.1


async def cv_matches(session: AsyncSession, registry: Registry, skills: Any) -> CvMatches:
    """The profile and every variant against a vacancy's skills (spec 011 §6.6): the same
    score the feed shows when ranked by each of them. No experience — no score, as in the feed."""
    today = date.today()
    profile = Profile.model_validate((await get_profile(session)).document)

    def score(mine: Experience) -> Match | None:
        return match(skills, mine, registry) if mine else None

    bases = await Bases(session).load()
    out: dict[int, Match | None] = {}
    for variant in bases.by_id.values():
        base = await bases.of(variant)
        resolution = resolve(base.profile, base.merged, registry, today)
        out[variant.id] = score(variant_experience(base.profile, resolution, registry, today))
    from vacancy_aggregator.domain import cv_documents

    documents = {
        d.id: score(cv_documents.experience(d, registry))
        for d in await cv_documents.all_documents(session)
    }
    return CvMatches(
        profile=score(profile_experience(profile, registry, today)),
        variants=out,
        documents=documents,
    )


# --- templates (spec 010 §3) ---------------------------------------------------------------------


def _own(row: CvTemplate) -> Template:
    return Template(id=str(row.id), name=row.name, engine=row.engine, body=row.body)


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
    """A registry skill was renamed: its references in the profile, its versions, variants and
    snapshot bases and TeX documents' skills follow (spec 017 §3, 020 §5.1); snapshot outputs
    never change."""
    for version in await session.scalars(select(CvProfileVersion)):
        renamed = rename_in_profile(version.document, old, new)
        if renamed != version.document:
            version.document = renamed
            version.document_hash = document_hash(renamed)
    for snapshot in await session.scalars(
        select(CvSnapshot).where(CvSnapshot.overrides.is_not(None))
    ):
        assert snapshot.overrides is not None
        overrides = rename_in_overrides(snapshot.overrides, old, new)
        if overrides != snapshot.overrides:
            snapshot.overrides = overrides
    for variant in await all_variants(session):
        overrides = rename_in_overrides(variant.overrides, old, new)
        if overrides != variant.overrides:
            variant.overrides = overrides
    from vacancy_aggregator.domain import cv_documents  # it builds on this module

    for document in await cv_documents.all_documents(session):  # spec 020 §5.1
        cv_documents.rename_skill(document, old, new)
    row = await get_profile(session)
    renamed_profile = rename_in_profile(row.document, old, new)
    if renamed_profile != row.document:
        row.document = renamed_profile
        row.version += 1
        await session.flush()
        await new_version(session, row)
    await session.flush()


def legacy_categories(path: Path) -> list[dict[str, Any]]:
    """The categories `skills.yaml` held before spec 018; [] if none or unreadable."""
    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, YAMLError):
        return []
    return registry_categories(data)


async def upgrade_documents(session: AsyncSession, categories: list[dict[str, Any]]) -> int:
    """Documents written before spec 018 are rewritten in its format (§4.1): the profile and its
    versions (the profile's number does not change), variants and snapshot bases. Idempotent;
    returns how many were rewritten."""
    done = 0

    def profile_doc(document: dict[str, Any]) -> dict[str, Any]:
        return Profile.model_validate(upgrade_profile(document, categories)).model_dump(mode="json")

    row = await get_profile(session)
    if profile_is_legacy(row.document):
        row.document = profile_doc(row.document)
        done += 1
    for version in await session.scalars(select(CvProfileVersion)):
        if profile_is_legacy(version.document):
            version.document = profile_doc(version.document)
            version.document_hash = document_hash(version.document)
            done += 1
    for variant in await all_variants(session):
        if overrides_are_legacy(variant.overrides):
            variant.overrides = clean(variant.overrides)
            done += 1
    for snapshot in await session.scalars(
        select(CvSnapshot).where(CvSnapshot.overrides.is_not(None))
    ):
        assert snapshot.overrides is not None
        if overrides_are_legacy(snapshot.overrides):
            snapshot.overrides = clean(snapshot.overrides)
            done += 1
    await session.flush()
    return done


def version_out(version: CvProfileVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "number": version.number,
        "document": version.document,
        "created_at": version.created_at.isoformat(),
    }


async def export_all(session: AsyncSession) -> dict[str, Any]:
    """Pinned variants carry their versions; a snapshot's child — the snapshot's base, so a JSON
    import without snapshots can flatten it (spec 017 §8)."""
    variants = await all_variants(session)
    version_ids = {v.profile_version_id for v in variants if v.profile_version_id}
    snapshot_ids = {v.parent_snapshot_id for v in variants if v.parent_snapshot_id}
    snapshots = (
        {
            s.id: s
            for s in await session.scalars(
                select(CvSnapshot).where(CvSnapshot.id.in_(snapshot_ids))
            )
        }
        if snapshot_ids
        else {}
    )
    versions = (
        list(
            await session.scalars(
                select(CvProfileVersion).where(CvProfileVersion.id.in_(version_ids))
            )
        )
        if version_ids
        else []
    )

    def variant_out(v: CvVariant) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": v.id,
            "name": v.name,
            "parent_id": v.parent_id,
            "vacancy_id": v.vacancy_id,
            "overrides": v.overrides,
        }
        if v.profile_version_id:
            out["profile_version_id"] = v.profile_version_id
        snapshot = snapshots.get(v.parent_snapshot_id) if v.parent_snapshot_id else None
        if snapshot is not None:
            out["parent_snapshot_id"] = snapshot.id
            out["snapshot_base"] = snapshot.overrides or {}
        return out

    documents = await session.scalars(select(CvDocument).order_by(CvDocument.id))
    return {
        "profile": (await get_profile(session)).document,
        "profile_versions": [version_out(x) for x in versions],
        "variants": [variant_out(v) for v in variants],
        "documents": [  # spec 020 §8
            {
                "id": d.id,
                "name": d.name,
                "body": d.body,
                "initial_body": d.initial_body,
                "lang": d.lang,
                "level": d.level,
                "note": d.note,
                "vacancy_id": d.vacancy_id,
                "source_variant_id": d.source_variant_id,
                "source_snapshot_id": d.source_snapshot_id,
                "experience": d.experience,
                "created_at": d.created_at.isoformat(),
            }
            for d in documents
        ],
        "templates": [
            t.model_dump(exclude={"builtin"})
            for t in await list_templates(session)
            if not t.builtin
        ],
    }


@dataclass
class Imported:
    """Exported ids → new ones; snapshot children were flattened: new variant id → (exported
    snapshot id, the variant's own overrides) to link them back when snapshots come too."""

    variants: dict[Any, int] = field(default_factory=dict)
    versions: dict[Any, int] = field(default_factory=dict)
    templates: dict[str, str] = field(default_factory=dict)
    flattened: dict[int, tuple[Any, dict[str, Any]]] = field(default_factory=dict)
    documents: dict[Any, int] = field(default_factory=dict)
    # New document id → the exported snapshot it was made from, to link when snapshots come too.
    document_snapshots: dict[int, Any] = field(default_factory=dict)


async def import_versions(
    session: AsyncSession,
    versions: list[Any],
    into: dict[Any, int],
    categories: list[dict[str, Any]] | None = None,
) -> None:
    """Profile versions of an export; one with the same document here is reused. `categories` —
    for documents written before spec 018 (`legacy.registry_categories`)."""
    for item in versions:
        if not isinstance(item, dict) or not isinstance(item.get("document"), dict):
            continue
        if item.get("id") in into:
            continue
        document = parse_profile(upgrade_profile(item["document"], categories)).model_dump(
            mode="json"
        )
        digest = document_hash(document)
        existing = await session.scalar(
            select(CvProfileVersion.id).where(CvProfileVersion.document_hash == digest).limit(1)
        )
        if existing is None:
            created = CvProfileVersion(
                number=int(item.get("number") or 0), document=document, document_hash=digest
            )
            session.add(created)
            await session.flush()
            existing = created.id
        into[item.get("id")] = existing


async def import_all(
    session: AsyncSession, data: dict[str, Any], categories: list[dict[str, Any]] | None = None
) -> Imported:
    """Replaces the profile, every variant and own template; ids are reassigned, parents and
    chosen templates follow; a vacancy that does not exist here is dropped. Snapshots in
    applications stay (their link is reset); a snapshot's child is flattened onto its base."""
    if (
        categories is None
    ):  # an export made before spec 018 still has its categories in the registry
        categories = legacy_categories(get_env().skills_path)
    profile = parse_profile(upgrade_profile(data.get("profile") or {}, categories))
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
    documents = data.get("documents")  # absent in exports made before spec 020: keep ours
    for d in documents or []:
        if not isinstance(d, dict) or not str(d.get("name") or "").strip():
            raise CvError(422, "импорт: у TeX-документа нет названия")
        if not isinstance(d.get("body"), str):
            raise CvError(422, f"импорт: у TeX-документа «{d['name']}» нет текста")

    row = await get_profile(session)
    row.document = profile.model_dump(mode="json")
    row.version += 1
    await session.execute(update(CvVariant).values(parent_id=None))
    for old in await all_variants(session):
        await session.delete(old)
    await session.execute(delete(CvTemplate))
    await session.flush()

    result = Imported()
    await import_versions(session, data.get("profile_versions") or [], result.versions, categories)
    template_ids = result.templates
    for t in templates:
        created_template = CvTemplate(
            name=str(t["name"]).strip(), engine=t["engine"], body=t["body"]
        )
        session.add(created_template)
        await session.flush()
        template_ids[str(t.get("id"))] = str(created_template.id)

    def overrides_of(v: dict[str, Any], key: str = "overrides") -> dict[str, Any]:
        overrides = clean(v.get(key) or {})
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
            own = overrides_of(v)
            root = v.get("parent_id") is None
            overrides = own
            if root and v.get("parent_snapshot_id") is not None:
                overrides = clean(merge(overrides_of(v, "snapshot_base"), own))
            created = CvVariant(
                name=str(v["name"]).strip(),
                parent_id=new_ids.get(v.get("parent_id")),
                vacancy_id=v.get("vacancy_id") if v.get("vacancy_id") in existing else None,
                overrides=overrides,
                profile_version_id=result.versions.get(v.get("profile_version_id"))
                if root
                else None,
            )
            session.add(created)
            await session.flush()
            new_ids[v.get("id")] = created.id
            if root and v.get("parent_snapshot_id") is not None:
                result.flattened[created.id] = (v["parent_snapshot_id"], own)
            pending.remove(v)
    result.variants = new_ids
    if documents is not None:
        await _import_documents(session, documents, result)
    await session.flush()
    await new_version(session, row)
    return result


async def _import_documents(
    session: AsyncSession, documents: list[dict[str, Any]], result: Imported
) -> None:
    """TeX documents are replaced like variants (spec 020 §8); their snapshots keep theirs."""
    await session.execute(delete(CvDocument))
    vacancy_ids = {d["vacancy_id"] for d in documents if isinstance(d.get("vacancy_id"), int)}
    existing = (
        set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(vacancy_ids))))
        if vacancy_ids
        else set()
    )
    for d in documents:
        experience = d.get("experience")
        if not isinstance(experience, dict):
            experience = {}
        created = CvDocument(
            name=str(d["name"]).strip(),
            body=d["body"],
            initial_body=d["initial_body"] if isinstance(d.get("initial_body"), str) else d["body"],
            lang=d.get("lang") if d.get("lang") in ("ru", "en") else None,
            level=d.get("level") if d.get("level") in LEVELS else None,
            note=d.get("note") if isinstance(d.get("note"), str) else None,
            vacancy_id=d.get("vacancy_id") if d.get("vacancy_id") in existing else None,
            source_variant_id=result.variants.get(d.get("source_variant_id")),
            experience={
                str(k): float(v)
                for k, v in experience.items()
                if isinstance(v, int | float) and not isinstance(v, bool) and v >= 0
            },
        )
        if isinstance(d.get("created_at"), str):
            with contextlib.suppress(ValueError):
                created.created_at = datetime.fromisoformat(d["created_at"])
        session.add(created)
        await session.flush()
        result.documents[d.get("id")] = created.id
        if d.get("source_snapshot_id") is not None and created.source_variant_id is None:
            result.document_snapshots[created.id] = d["source_snapshot_id"]
