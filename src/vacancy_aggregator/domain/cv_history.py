"""The profile's history: its versions, what changed between them, rollback (spec 024)."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.divergence import Divergence, divergence
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.profile_diff import profile_diff
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import CvProfile, CvProfileVersion, CvSnapshot, CvVariant
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.cv import CvError


class VersionRow(BaseModel):
    id: int
    number: int
    created_at: datetime
    is_current: bool
    restorable: bool  # its document differs from the current one (§5.1)
    restored_from: int | None
    previous_id: int | None
    change_count: int
    sections: list[str]
    snapshots: int
    variants: int


class VersionDiff(BaseModel):
    against_number: int | None
    against_date: datetime | None
    report: Divergence | None  # None — the oldest version kept, nothing to compare it with


class AffectedVariant(BaseModel):
    id: int
    name: str
    orphans: int
    new_errors: int


class RestorePreview(BaseModel):
    report: Divergence
    variants: list[AffectedVariant]


def _sections(report: Divergence) -> list[str]:
    return list(dict.fromkeys(c.section for c in report.changes))


async def _reference_counts(session: AsyncSession, column: Any) -> dict[int, int]:
    rows = await session.execute(
        select(column, func.count()).where(column.is_not(None)).group_by(column)
    )
    return {version_id: count for version_id, count in rows}


async def list_versions(session: AsyncSession) -> list[VersionRow]:
    """Newest first, without documents; each with a summary against the one before it."""
    await cv_domain.ensure_version(session)
    rows = list(
        await session.scalars(select(CvProfileVersion).order_by(CvProfileVersion.id.desc()))
    )
    snapshots = await _reference_counts(session, CvSnapshot.profile_version_id)
    variants = await _reference_counts(session, CvVariant.profile_version_id)
    parsed = [(row, Profile.model_validate(row.document)) for row in rows]
    current = rows[0]
    out = []  # compared parsed: an old document may just lack a newer field's default
    for i, (row, profile) in enumerate(parsed):
        previous = parsed[i + 1] if i + 1 < len(parsed) else None
        report = profile_diff(previous[1], profile) if previous else None
        out.append(
            VersionRow(
                id=row.id,
                number=row.number,
                created_at=row.created_at,
                is_current=row.id == current.id,
                restorable=profile != parsed[0][1],
                restored_from=row.restored_from,
                previous_id=previous[0].id if previous else None,
                change_count=len(report.changes) if report else 0,
                sections=_sections(report) if report else [],
                snapshots=snapshots.get(row.id, 0),
                variants=variants.get(row.id, 0),
            )
        )
    return out


async def version_diff(
    session: AsyncSession, version_id: int, against: int | None = None
) -> VersionDiff:
    """`against` → the version; by default the kept version just before it."""
    version = await cv_domain.get_version(session, version_id)
    base = (
        await cv_domain.get_version(session, against)
        if against is not None
        else await session.scalar(
            select(CvProfileVersion)
            .where(CvProfileVersion.id < version_id)
            .order_by(CvProfileVersion.id.desc())
            .limit(1)
        )
    )
    if base is None:
        return VersionDiff(against_number=None, against_date=None, report=None)
    return VersionDiff(
        against_number=base.number,
        against_date=base.created_at,
        report=profile_diff(
            Profile.model_validate(base.document), Profile.model_validate(version.document)
        ),
    )


async def _affected_variants(
    session: AsyncSession, target: Profile, registry: Any
) -> list[AffectedVariant]:
    """Variants on the current profile that the rollback leaves with new orphans or errors;
    pinned ones and snapshots do not follow the profile (spec 024 §5.1)."""
    bases = await cv_domain.Bases(session).load()
    today = date.today()
    out = []
    for variant in bases.by_id.values():
        base = await bases.of(variant)
        if base.version is not None:
            continue
        before = resolve(base.profile, base.merged, registry, today)
        after = resolve(target, base.merged, registry, today)
        report = divergence(before.cv, after.cv, before.issues, after.issues)
        if report.orphans or report.new_errors:
            out.append(
                AffectedVariant(
                    id=variant.id,
                    name=variant.name,
                    orphans=len(report.orphans),
                    new_errors=len(report.new_errors),
                )
            )
    return out


async def restore_preview(session: AsyncSession, version_id: int, registry: Any) -> RestorePreview:
    version = await cv_domain.get_version(session, version_id)
    target = Profile.model_validate(version.document)
    current = Profile.model_validate((await cv_domain.get_profile(session)).document)
    return RestorePreview(
        report=profile_diff(current, target),
        variants=await _affected_variants(session, target, registry),
    )


async def restore_version(
    session: AsyncSession, version_id: int, expected: int | None
) -> CvProfile:
    """A new version with the old document; the ones in between stay (spec 024 §2)."""
    target = await cv_domain.get_version(session, version_id)
    # Pruning inside the save may delete the target itself: keep what is needed from it.
    number, document = target.number, target.document
    row = await cv_domain.get_profile(session)
    same = cv_domain.parse_profile(document) == cv_domain.parse_profile(row.document)
    if same and expected in (None, row.version):
        raise CvError(409, "профиль уже совпадает с этой версией")
    saved = await cv_domain.save_profile(session, document, expected)
    created = await cv_domain.ensure_version(session, saved)
    created.restored_from = number
    await session.flush()
    return saved
