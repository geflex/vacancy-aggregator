"""Copying resumes (spec 016 §7), snapshots as a base and divergence (spec 017)."""

import copy
from datetime import date, datetime

from pydantic import BaseModel, ValidationError
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.divergence import Divergence, divergence
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.render import TemplateError, render
from vacancy_aggregator.cv.resolve import Issue, ResolvedCv, resolve
from vacancy_aggregator.db.models import (
    CvSnapshot,
    CvVariant,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.skills.registry import Registry

from .files import _UNSET
from .snapshots import get_snapshot

# --- copying (spec 016 §7) -----------------------------------------------------------------------


async def copy_variant(
    session: AsyncSession,
    variant_id: int,
    *,
    name: str | None = None,
    parent_id: int | None = _UNSET,
    vacancy_id: int | None = None,
) -> CvVariant:
    """Same overrides, by default the same parent; children are not copied."""
    source = await cv_domain.get_variant(session, variant_id)
    return await cv_domain.create_variant(
        session,
        (name or "").strip() or f"{source.name} (копия)",
        parent_id=source.parent_id if parent_id is _UNSET else parent_id,
        vacancy_id=vacancy_id,
        overrides=copy.deepcopy(source.overrides),
        purpose_source=source,
    )


async def copy_variant_child(
    session: AsyncSession,
    variant_id: int,
    *,
    name: str | None = None,
    vacancy_id: int | None = None,
) -> CvVariant:
    """A heir of a variant (spec 016 §7): its parent is the variant, its own overrides are empty,
    so it inherits the variant's chain — including its snapshot base and pinning."""
    source = await cv_domain.get_variant(session, variant_id)
    return await cv_domain.create_variant(
        session,
        (name or "").strip() or f"{source.name} — наследник",
        parent_id=source.id,
        vacancy_id=vacancy_id,
    )


# --- snapshots as a base (spec 017) --------------------------------------------------------------

NO_BASE = "снимок сделан до версий профиля — копировать его и наследоваться от него нельзя"


NO_BASE_DOCUMENT = "снимок TeX-документа не основан на профиле — копировать его можно как TeX"


def _require_base(snapshot: CvSnapshot) -> int:
    if snapshot.document_id is not None:
        raise CvError(409, NO_BASE_DOCUMENT)
    if snapshot.overrides is None or snapshot.profile_version_id is None:
        raise CvError(409, NO_BASE)
    return snapshot.profile_version_id


async def _pin(session: AsyncSession, snapshot: CvSnapshot, base: str) -> int | None:
    """The version a copy is pinned to: the snapshot's for «как в снимке», unless it is the
    current one anyway (spec 017 §5.2)."""
    version_id = _require_base(snapshot)
    if base not in ("snapshot", "current"):
        raise CvError(422, "основа: snapshot или current")
    if base == "current":
        return None
    current = await cv_domain.ensure_version(session)
    version = await cv_domain.get_version(session, version_id)
    return None if current.document_hash == version.document_hash else version_id


async def copy_snapshot(
    session: AsyncSession,
    snapshot_id: int,
    *,
    name: str | None = None,
    vacancy_id: int | None = None,
    base: str = "snapshot",
    child: bool = False,
) -> CvVariant:
    """A copy (own overrides = the snapshot's base) or a child (inherits it) of a snapshot."""
    snapshot = await get_snapshot(session, snapshot_id)
    pin = await _pin(session, snapshot, base)
    default = f"{snapshot.name} — наследник" if child else f"{snapshot.name} (копия)"
    variant = await cv_domain.create_variant(
        session,
        (name or "").strip() or default,
        vacancy_id=vacancy_id,
        overrides={} if child else copy.deepcopy(snapshot.overrides or {}),
        purpose_source=snapshot,
    )
    variant.parent_snapshot_id = snapshot.id if child else None
    variant.profile_version_id = pin
    await session.flush()
    await session.refresh(variant)
    return variant


async def rebase(session: AsyncSession, variant_id: int) -> CvVariant:
    """The chain's root moves to the current profile; overrides stay (spec 017 §6)."""
    variant = await cv_domain.get_variant(session, variant_id)
    root = (await cv_domain.Bases(session).of(variant)).root
    if root.profile_version_id is None:
        raise CvError(409, "вариант уже на текущем профиле")
    root.profile_version_id = None
    root.updated_at = func.now()
    await session.flush()
    await session.refresh(variant)
    return variant


async def _text_of(session: AsyncSession, cv: ResolvedCv) -> str | None:
    try:
        template = await cv_domain.template_for(session, cv.layout.text_template, "text")
        return render(cv, template)
    except (CvError, TemplateError):
        return None


class VariantDivergence(BaseModel):
    pinned: bool
    version_number: int | None
    version_date: datetime | None
    current_number: int
    report: Divergence | None
    count: int  # changes in the report, for the editor's banner


def _count(report: Divergence) -> int:
    return (
        len(report.changes)
        + len(report.skills_added)
        + len(report.skills_removed)
        + len(report.orphans)
        + len(report.new_errors)
    )


async def variant_divergence(
    session: AsyncSession, variant_id: int, registry: Registry
) -> VariantDivergence:
    """A pinned variant against the same overrides on the current profile (spec 017 §6, §7)."""
    variant = await cv_domain.get_variant(session, variant_id)
    bases = await cv_domain.Bases(session).load()
    base = await bases.of(variant)
    current = await cv_domain.ensure_version(session)
    if base.version is None:
        return VariantDivergence(
            pinned=False,
            version_number=None,
            version_date=None,
            current_number=current.number,
            report=None,
            count=0,
        )
    today = date.today()
    old = resolve(base.profile, base.merged, registry, today)
    assert bases.current is not None
    new = resolve(bases.current, base.merged, registry, today)
    report = divergence(
        old.cv,
        new.cv,
        old.issues,
        new.issues,
        await _text_of(session, old.cv),
        await _text_of(session, new.cv),
    )
    return VariantDivergence(
        pinned=True,
        version_number=base.version.number,
        version_date=base.version.created_at,
        current_number=current.number,
        report=report,
        count=_count(report),
    )


class SnapshotDivergence(BaseModel):
    has_base: bool
    version_number: int | None
    version_date: datetime | None
    current_number: int
    same_version: bool
    report: Divergence | None


async def snapshot_divergence(
    session: AsyncSession, snapshot_id: int, registry: Registry
) -> SnapshotDivergence:
    """The snapshot against its base on the current profile — what a copy on the current
    profile would change (spec 017 §5.2, §7)."""
    snapshot = await get_snapshot(session, snapshot_id)
    current = await cv_domain.ensure_version(session)
    if snapshot.overrides is None or snapshot.profile_version_id is None:
        return SnapshotDivergence(
            has_base=False,
            version_number=None,
            version_date=None,
            current_number=current.number,
            same_version=False,
            report=None,
        )
    version = await cv_domain.get_version(session, snapshot.profile_version_id)
    profile = Profile.model_validate((await cv_domain.get_profile(session)).document)
    new = resolve(profile, snapshot.overrides, registry, date.today())
    try:
        old_cv = ResolvedCv.model_validate((snapshot.resolved or {})["cv"])
        old_issues = [Issue.model_validate(i) for i in (snapshot.resolved or {}).get("issues", [])]
    except (KeyError, ValidationError):  # the model changed since: compare by the base
        old = resolve(
            Profile.model_validate(version.document), snapshot.overrides, registry, date.today()
        )
        old_cv, old_issues = old.cv, old.issues
    report = divergence(
        old_cv, new.cv, old_issues, new.issues, snapshot.plain_text, await _text_of(session, new.cv)
    )
    return SnapshotDivergence(
        has_base=True,
        version_number=version.number,
        version_date=version.created_at,
        current_number=current.number,
        same_version=version.document_hash == current.document_hash,  # spec 024 §3
        report=report,
    )
