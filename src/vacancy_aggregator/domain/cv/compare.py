"""Comparing two resumes (spec 032): sides, their edits, the report and the ordered lists."""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.compare import OrderedList, ordered_lists, resume_diff
from vacancy_aggregator.cv.divergence import Divergence
from vacancy_aggregator.cv.edits import EditItem, Edits, effective, from_items, mark_shared
from vacancy_aggregator.cv.model import Lang
from vacancy_aggregator.cv.render import TemplateError, render
from vacancy_aggregator.cv.resolve import (
    DEFAULT_TEXT_TEMPLATE,
    Issue,
    Resolution,
    ResolvedCv,
    resolve,
)
from vacancy_aggregator.db.models import CvVariant
from vacancy_aggregator.skills.registry import Registry

from .errors import CvError
from .templates import template_for
from .variants import Base, Bases


class CompareSide(BaseModel):
    kind: Literal["variant", "base"]
    id: int | None  # the variant; none for its base
    name: str
    lang: str
    own: Edits  # the variant's own edits
    inherited: Edits  # from its parents and a snapshot; for a base — all of its overrides
    errors: list[str]
    warnings: list[str]
    orphans: list[str]


class CompareTexts(BaseModel):
    left: str
    right: str


class CvCompare(BaseModel):
    left: CompareSide
    right: CompareSide
    report: Divergence  # `text_diff` is the neutral one, for the empty check
    text_neutral: CompareTexts  # both TXT outputs through the built-in template (spec 032 §3.2)
    text_own: CompareTexts  # through each side's own TXT template
    lists: list[OrderedList]


@dataclass
class _Side:
    kind: Literal["variant", "base"]
    variant: CvVariant | None
    base: Base
    resolution: Resolution
    name: str

    @property
    def cv(self) -> ResolvedCv:
        return self.resolution.cv


def _base_name(base: Base, variant: CvVariant, bases: Bases) -> str:
    """What the base of `variant` is, as the right side is labelled (spec 032 §3.1)."""
    parent = bases.by_id.get(variant.parent_id) if variant.parent_id is not None else None
    if parent is not None:
        return f"Основа: вариант «{parent.name}»"
    if variant.parent_snapshot_id is not None and base.snapshot is not None:
        return f"Основа: снимок «{base.snapshot.name}»"
    if base.version is not None:
        return f"Основа: профиль (версия {base.version.number})"
    return "Основа: профиль"


def _issues(issues: list[Issue]) -> tuple[list[str], list[str], list[str]]:
    orphans = [
        i.message + f" ({i.ref.removeprefix('orphan:')})"
        for i in issues
        if i.ref.startswith("orphan:")
    ]
    errors = [
        i.message for i in issues if i.severity == "error" and not i.ref.startswith("orphan:")
    ]
    warnings = [
        i.message for i in issues if i.severity == "warning" and not i.ref.startswith("orphan:")
    ]
    return errors, warnings, orphans


def _edits(items: list[EditItem]) -> tuple[Edits, Edits]:
    return from_items([i for i in items if i.own]), from_items([i for i in items if not i.own])


def _side(
    kind: Literal["variant", "base"],
    variant: CvVariant | None,
    resolution: Resolution,
    name: str,
    items: list[EditItem],
) -> CompareSide:
    own, inherited = _edits(items)
    errors, warnings, orphans = _issues(resolution.issues)
    return CompareSide(
        kind=kind,
        id=variant.id if variant is not None else None,
        name=variant.name if variant is not None else name,
        lang=resolution.cv.lang,
        own=own,
        inherited=inherited,
        errors=errors,
        warnings=warnings,
        orphans=orphans,
    )


async def _text(session: AsyncSession, cv: ResolvedCv, template_id: str) -> str:
    """A TXT output, falling back to the built-in template when a custom one does not build."""
    try:
        template = await template_for(session, template_id, "text")
        return render(cv, template)
    except TemplateError:
        neutral = await template_for(session, DEFAULT_TEXT_TEMPLATE, "text")
        return render(cv, neutral)


async def _payload(
    session: AsyncSession,
    left: _Side,
    left_items: list[EditItem],
    right: _Side,
    right_items: list[EditItem],
) -> CvCompare:
    """Both sides' texts, edits and lists: what the compare screen shows (spec 032 §4)."""
    mark_shared(left_items, right_items)
    left_text = await _text(session, left.cv, DEFAULT_TEXT_TEMPLATE)
    right_text = await _text(session, right.cv, DEFAULT_TEXT_TEMPLATE)
    left_own = await _text(session, left.cv, left.cv.layout.text_template)
    right_own = await _text(session, right.cv, right.cv.layout.text_template)
    return CvCompare(
        left=_side(left.kind, left.variant, left.resolution, left.name, left_items),
        right=_side(right.kind, right.variant, right.resolution, right.name, right_items),
        report=resume_diff(left.cv, right.cv, left_text, right_text),
        text_neutral=CompareTexts(left=left_text, right=right_text),
        text_own=CompareTexts(left=left_own, right=right_own),
        lists=ordered_lists(left.cv, right.cv),
    )


async def compare(
    session: AsyncSession, left_id: int, right_id: int | None, registry: Registry
) -> CvCompare:
    """Two variants, or the left one and its base (spec 032 §3.1); `right_id=None` — the base."""
    bases = await Bases(session).load()
    left_variant = bases.by_id.get(left_id)
    if left_variant is None:
        raise CvError(404, "вариант резюме не найден")
    right_variant = None
    if right_id is not None:
        if right_id == left_id:
            raise CvError(422, "выберите разные варианты")
        right_variant = bases.by_id.get(right_id)
        if right_variant is None:
            raise CvError(404, "вариант резюме не найден")
    today = date.today()
    left_base = await bases.of(left_variant)
    left = _Side(
        kind="variant",
        variant=left_variant,
        base=left_base,
        resolution=resolve(left_base.profile, left_base.merged, registry, today),
        name=left_variant.name,
    )
    if right_variant is not None:
        right_base = await bases.of(right_variant)
        right = _Side(
            kind="variant",
            variant=right_variant,
            base=right_base,
            resolution=resolve(right_base.profile, right_base.merged, registry, today),
            name=right_variant.name,
        )
        right_items = effective(
            right_base.merged, right_variant.overrides, right_base.inherited, right_base.profile
        )
    else:
        right = _Side(
            kind="base",
            variant=None,
            base=left_base,
            resolution=resolve(left_base.profile, left_base.inherited, registry, today),
            name=_base_name(left_base, left_variant, bases),
        )
        right_items = effective(left_base.inherited, {}, left_base.inherited, left_base.profile)
    left_items = effective(
        left_base.merged, left_variant.overrides, left_base.inherited, left_base.profile
    )
    return await _payload(session, left, left_items, right, right_items)


async def compare_with_overrides(
    session: AsyncSession,
    variant: CvVariant,
    overrides: dict[str, Any],
    registry: Registry,
    name: str,
    *,
    today: date | None = None,
    lang: Lang | None = None,
) -> CvCompare:
    """The variant and a candidate on the same base with `overrides` as its own (spec 037 §5.1).

    The candidate is not saved: it exists only for the comparison. Its inherited layer is the
    variant's, so only what `overrides` adds to the variant is shown as a difference."""
    bases = await Bases(session).load()
    base = await bases.of(variant)
    candidate = Base(
        profile=base.profile,
        version=base.version,
        layers=[base.inherited, overrides],
        root=base.root,
        snapshot=base.snapshot,
    )
    moment = today or date.today()
    left = _Side(
        kind="variant",
        variant=variant,
        base=base,
        resolution=resolve(base.profile, base.merged, registry, moment, lang=lang),
        name=variant.name,
    )
    right = _Side(
        kind="variant",
        variant=None,
        base=candidate,
        resolution=resolve(base.profile, candidate.merged, registry, moment, lang=lang),
        name=name,
    )
    left_items = effective(base.merged, variant.overrides or {}, base.inherited, base.profile)
    right_items = effective(candidate.merged, overrides, candidate.inherited, base.profile)
    return await _payload(session, left, left_items, right, right_items)
