"""TeX documents: hand-edited LaTeX resumes in the library (spec 020).

A document is built like a variant's LaTeX (LuaLaTeX, the same PDF cache), but its text is not
tied to the profile. Its «my skills» for the match are copied from where it was made and edited
by hand (§5.1): stored as `{skill name: years}`, keyed for the match on the fly.
"""

import re
from datetime import date
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv import latex
from vacancy_aggregator.cv.cache import get_cache
from vacancy_aggregator.cv.match import Experience, longer, skill_key, variant_experience
from vacancy_aggregator.cv.pdf import page_count
from vacancy_aggregator.db.models import CvDocument, CvSnapshot, CvVariant, Vacancy
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.domain.cv.purpose import SpecializationChange
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key

type Origin = Literal["empty", "variant", "snapshot", "document"]

SKELETON = r"""\documentclass[a4paper,11pt]{article}
\usepackage{fontspec}
\setmainfont{Tinos}
\usepackage[margin=2cm]{geometry}

\begin{document}

\end{document}
"""
MAX_UPLOAD_BYTES = 1_000_000
SOURCE_TYPE = "text/x-tex"


async def get(session: AsyncSession, document_id: int) -> CvDocument:
    document = await session.get(CvDocument, document_id)
    if document is None:
        raise CvError(404, "TeX-документ не найден")
    return document


# --- building (§4.1) -----------------------------------------------------------------------------


def _error_line(log: str) -> int | None:
    """LuaLaTeX marks the failing line of the input as `l.<n>`; the document is the input."""
    found = re.search(r"^l\.(\d+)", log, re.MULTILINE)
    return int(found.group(1)) if found else None


async def build(body: str) -> tuple[bytes, bool]:
    """The PDF of a text (from the cache, shared with variants: spec 011 §2) and whether it was
    cached; a LaTeX error → 422 with the line and LuaLaTeX's log."""

    async def run() -> bytes:
        try:
            return await latex.build(body)
        except latex.LatexError as exc:
            line = _error_line(exc.log)
            message = f"{exc}, строка {line}" if line else str(exc)
            raise CvError(422, message, [exc.log] if exc.log else []) from exc

    return await get_cache().get_or_build("latex", body, run)


async def _record_build(document: CvDocument) -> None:
    """Build the saved text and remember the result for the list and filters (§4.1)."""
    try:
        pdf, _ = await build(document.body)
    except CvError as exc:
        document.build_ok, document.build_pages = False, None
        document.build_error = str(exc)
        return
    document.build_ok, document.build_pages, document.build_error = True, page_count(pdf), None


def pdf_name(document: CvDocument) -> str:
    stem = re.sub(r'[\\/:*?"<>|]+', " ", document.name).strip() or "cv"
    return f"{stem}.pdf"


def source_name(document: CvDocument) -> str:
    return pdf_name(document).removesuffix(".pdf") + ".tex"


# --- skills for the match (§5.1) -----------------------------------------------------------------


def _named(
    experience: Experience, names: dict[str, str], registry: Registry
) -> dict[str, float | None]:
    """Keyed experience → by names: the name it was written with, else the registry's; «not a
    skill» is dropped (007 §3.2)."""
    out: dict[str, float | None] = {}
    for k, years in experience.items():
        canonical = registry.canonical(k)
        if canonical == NOT_SKILL:
            continue
        name = names.get(k) or canonical or k
        out[name] = None if years is None else round(years, 2)
    return out


def _names_of(cv: Any, registry: Registry) -> dict[str, str]:
    """Skill key → its name as the resolved resume writes it (stacks and core skills; `extra_skills`
    — of snapshots made before 018 §3.7)."""
    names: dict[str, str] = {}
    if not isinstance(cv, dict):
        return names
    raw: list[Any] = [*(cv.get("core_skills") or []), *(cv.get("extra_skills") or [])]
    for company in cv.get("companies") or []:
        if isinstance(company, dict):
            raw += company.get("skills") or []
    for name in raw:
        if not (isinstance(name, str) and name.strip()):
            continue
        if (k := skill_key(name, registry)) is not None:  # «not a skill» is not stored (007 §3.2)
            names.setdefault(k, registry.canonical(name) or name)
    return names


def experience(document: CvDocument, registry: Registry) -> Experience:
    """The document's «my skills» keyed as the match wants them."""
    out: Experience = {}
    for name, years in (document.experience or {}).items():
        if (k := skill_key(name, registry)) is None:
            continue
        out[k] = longer(out.get(k), None if years is None else float(years))
    return out


def clean_experience(raw: dict[str, Any], registry: Registry) -> dict[str, float | None]:
    """An edited skill list: registry names, non-negative years or none (without years, 018
    §3.6), one entry per skill."""
    out: dict[str, float | None] = {}
    seen: set[str] = set()
    for name, years in raw.items():
        name = " ".join(str(name).split())
        if not name:
            continue
        if years is not None and (
            not isinstance(years, int | float) or isinstance(years, bool) or years < 0
        ):
            raise CvError(422, f"опыт навыка {name}: число лет ≥ 0 или пусто")
        if (canonical := registry.canonical(name)) == NOT_SKILL:
            continue
        name = canonical or name
        if (k := key(name)) in seen:
            continue
        seen.add(k)
        out[name] = None if years is None else round(float(years), 2)
    return out


def rename_skill(document: CvDocument, old: str, new: str) -> None:
    """A registry skill was renamed (009 §3.4): the document's list follows."""
    items = document.experience or {}
    if not any(key(name) == key(old) for name in items):
        return
    renamed: dict[str, float | None] = {}
    for name, years in items.items():
        name = new if key(name) == key(old) else name
        renamed[name] = longer(renamed.get(name), years) if name in renamed else years
    document.experience = renamed


# --- creating (§3) -------------------------------------------------------------------------------


async def _check_vacancy(session: AsyncSession, vacancy_id: int | None) -> None:
    if vacancy_id is not None and await session.get(Vacancy, vacancy_id) is None:
        raise CvError(422, "вакансия не найдена")


def _check_props(lang: str | None) -> None:
    if lang is not None and lang not in ("ru", "en"):
        raise CvError(422, "язык: ru или en")


async def create(
    session: AsyncSession,
    resumes: ResumeStore,
    registry: Registry,
    *,
    origin: Origin,
    source_id: int | None = None,
    name: str | None = None,
    vacancy_id: int | None = None,
) -> CvDocument:
    """A new document from a variant's `.tex`, a snapshot's `.tex`, another document or empty."""
    await _check_vacancy(session, vacancy_id)
    name = (name or "").strip() or None
    if origin != "empty" and source_id is None:
        raise CvError(422, "не указано, из чего делать TeX-документ")
    document = CvDocument(name="", body="", initial_body="", vacancy_id=vacancy_id, experience={})
    if origin == "empty":
        document.name = name or "TeX-документ"
        document.body = SKELETON
    elif origin == "variant":
        assert source_id is not None
        variant = await session.get(CvVariant, source_id)
        if variant is None:
            raise CvError(404, "вариант резюме не найден")
        built = await cv_domain.build(session, variant, registry, pdf=False)
        if built.engine != "latex":
            raise CvError(422, "шаблон PDF варианта — не LaTeX: TeX-документ из него не сделать")
        profile, _, resolution = await cv_domain.resolve_variant(session, variant, registry)
        keyed = variant_experience(profile, resolution, registry, date.today())
        names = _names_of(resolution.cv.model_dump(mode="json"), registry)
        document.name = name or f"{variant.name} (TeX)"
        document.specializations = list(variant.specializations)
        document.note = variant.note or None
        document.body = built.source
        document.lang = resolution.cv.lang
        document.experience = _named(keyed, names, registry)
        document.source_variant_id = variant.id
    elif origin == "snapshot":
        assert source_id is not None
        snapshot = await session.get(CvSnapshot, source_id)
        if snapshot is None:
            raise CvError(404, "снимок резюме не найден")
        if not snapshot.source_path or not (snapshot.source_name or "").endswith(".tex"):
            raise CvError(422, "у снимка нет исходника LaTeX")
        try:
            body = resumes.path(snapshot.source_path).read_text("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise CvError(422, "исходник снимка не читается") from exc
        resolved = snapshot.resolved or {}
        names = _names_of(resolved.get("cv"), registry)
        document.name = name or f"{snapshot.name} (TeX)"
        document.specializations = list(snapshot.specializations)
        document.note = snapshot.note or None
        document.body = body
        document.lang = snapshot.lang
        if snapshot.document_id is not None:  # a snapshot of a document keeps its names
            origin_doc = await session.get(CvDocument, snapshot.document_id)
            names |= {key(n): n for n in (origin_doc.experience if origin_doc else {}) or {}}
        document.experience = _named(snapshot.experience or {}, names, registry)
        document.source_snapshot_id = snapshot.id
    else:
        assert source_id is not None
        source = await get(session, source_id)
        document.name = name or f"{source.name} (копия)"
        document.body = source.body
        document.initial_body = source.initial_body
        document.lang, document.note = source.lang, source.note
        document.specializations = list(source.specializations)
        document.experience = dict(source.experience or {})
        document.source_variant_id = source.source_variant_id
        document.source_snapshot_id = source.source_snapshot_id
    if origin != "document":
        document.initial_body = document.body
    await _record_build(document)
    session.add(document)
    await session.flush()
    await session.refresh(document)
    return document


def is_tex(filename: str) -> bool:
    return filename.lower().endswith(".tex")


def read_tex(filename: str, content: bytes) -> tuple[str, str]:
    """An uploaded `.tex` (UTF-8, up to 1 MB) → (name without the extension, text)."""
    if not is_tex(filename):
        raise CvError(422, "нужен файл .tex")
    if len(content) > MAX_UPLOAD_BYTES:
        raise CvError(422, "файл больше 1 МБ")
    try:
        body = content.decode("utf-8").removeprefix("﻿")
    except UnicodeDecodeError as exc:
        raise CvError(422, "файл не в UTF-8") from exc
    if not body.strip():
        raise CvError(422, "пустой файл")
    stem = filename.rsplit("/", 1)[-1][: -len(".tex")].strip() or "TeX-документ"
    return stem, body


async def upload(
    session: AsyncSession, filename: str, content: bytes, *, vacancy_id: int | None = None
) -> CvDocument:
    """A document from an uploaded `.tex` (UTF-8, up to 1 MB), without a base."""
    await _check_vacancy(session, vacancy_id)
    stem, body = read_tex(filename, content)
    document = CvDocument(
        name=stem, body=body, initial_body=body, vacancy_id=vacancy_id, experience={}
    )
    await _record_build(document)
    session.add(document)
    await session.flush()
    await session.refresh(document)
    return document


# --- editing (§4) --------------------------------------------------------------------------------


async def save_body(session: AsyncSession, document_id: int, body: str, version: int) -> CvDocument:
    """Save the text; a stale `version` (edited elsewhere) → 409. The saved text is built."""
    document = await get(session, document_id)
    if version != document.version:
        raise CvError(409, "документ изменён в другом окне — обновите страницу")
    if body != document.body:
        document.body = body
        document.version += 1
        await _record_build(document)
        document.updated_at = func.now()
    await session.flush()
    await session.refresh(document)
    return document


_UNSET: Any = object()


async def update(
    session: AsyncSession,
    document_id: int,
    registry: Registry,
    *,
    name: str | None = None,
    lang: str | None = _UNSET,
    note: str | None = _UNSET,
    specializations: SpecializationChange | None = None,
    vacancy_id: int | None = _UNSET,
    skills: dict[str, Any] | None = None,
) -> CvDocument:
    document = await get(session, document_id)
    if specializations is not None:
        specializations.apply(document)
    _check_props(None if lang is _UNSET else lang)
    if name is not None:
        if not name.strip():
            raise CvError(422, "название не может быть пустым")
        document.name = name.strip()
    if lang is not _UNSET:
        document.lang = lang
    if note is not _UNSET:
        document.note = note or None
    if vacancy_id is not _UNSET:
        await _check_vacancy(session, vacancy_id)
        document.vacancy_id = vacancy_id
    if skills is not None:
        document.experience = clean_experience(skills, registry)
    document.updated_at = func.now()
    await session.flush()
    await session.refresh(document)
    return document


async def delete(session: AsyncSession, document_id: int) -> None:
    """Its snapshots stay (they lose the link, §4.3)."""
    document = await get(session, document_id)
    await session.delete(document)
    await session.flush()


async def find(session: AsyncSession, document_id: int | None) -> CvDocument | None:
    return await session.get(CvDocument, document_id) if document_id else None


async def snapshots_of(session: AsyncSession, document_id: int) -> list[CvSnapshot]:
    """Snapshots taken from the document, newest first (spec 020 §6)."""
    return list(
        await session.scalars(
            select(CvSnapshot)
            .where(CvSnapshot.document_id == document_id)
            .order_by(CvSnapshot.created_at.desc())
        )
    )


async def all_documents(session: AsyncSession) -> list[CvDocument]:
    return list(await session.scalars(select(CvDocument).order_by(CvDocument.id)))
