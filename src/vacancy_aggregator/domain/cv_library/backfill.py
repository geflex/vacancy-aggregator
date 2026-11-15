"""Moving old applications into the library (spec 016 §3.4, §4.2)."""

from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.match import variant_experience
from vacancy_aggregator.db.models import (
    Application,
    CvFile,
    CvSnapshot,
    CvVariant,
)
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.skills.registry import Registry

from .common import sha256_of
from .snapshots import _text

# --- moving old applications in (spec 016 §3.4, §4.2) --------------------------------------------


async def backfill(session: AsyncSession, resumes: ResumeStore, registry: Registry) -> int:
    """Every application without a library item gets one; idempotent. Returns how many."""
    applications = list(
        await session.scalars(
            select(Application)
            .where(Application.cv_snapshot_id.is_(None), Application.cv_file_id.is_(None))
            .order_by(Application.id)
        )
    )
    done = 0
    for application in applications:
        if application.cv_variant_id is not None or application.resume_source_path:
            application.cv_snapshot_id = (await _legacy_snapshot(session, application, registry)).id
            done += 1
            continue
        path = resumes.path(application.resume_path)
        if not path.is_file():
            continue
        digest = sha256_of(path.read_bytes())
        item = await session.scalar(
            select(CvFile).where(CvFile.sha256 == digest).order_by(CvFile.id).limit(1)
        )
        if item is None:
            item = CvFile(
                name=Path(application.resume_name).stem,
                filename=application.resume_name,
                content_type=application.resume_type,
                size=application.resume_size,
                path=application.resume_path,
                sha256=digest,
                origin="application",
                created_at=application.applied_at,
                updated_at=application.applied_at,
            )
            session.add(item)
            await session.flush()
        application.cv_file_id = item.id
        done += 1
    await session.flush()
    return done


async def _legacy_snapshot(
    session: AsyncSession, application: Application, registry: Registry
) -> CvSnapshot:
    """The PDF and source are the application's (what was sent); the rest — the variant as it
    is now, if it is still there."""
    variant = (
        await session.get(CvVariant, application.cv_variant_id)
        if application.cv_variant_id
        else None
    )
    snapshot = CvSnapshot(
        name=variant.name if variant else Path(application.resume_name).stem,
        cv_variant_id=variant.id if variant else None,
        pdf_name=application.resume_name,
        pdf_path=application.resume_path,
        pdf_size=application.resume_size,
        source_name=application.resume_source_name,
        source_type=application.resume_source_type,
        source_path=application.resume_source_path,
        created_at=application.applied_at,
        updated_at=application.applied_at,
    )
    if variant is not None:
        try:
            profile, _, resolution = await cv_domain.resolve_variant(session, variant, registry)
            snapshot.lang = resolution.cv.lang
            snapshot.level = resolution.cv.level
            snapshot.direction = resolution.cv.direction
            snapshot.resolved = resolution.model_dump(mode="json", exclude={"elements"})
            snapshot.experience = variant_experience(profile, resolution, registry, date.today())
            snapshot.errors = len(resolution.errors)
            snapshot.warnings = len(resolution.issues) - len(resolution.errors)
            snapshot.markdown = await _text(session, variant, registry, "markdown")
            snapshot.plain_text = await _text(session, variant, registry, "text")
        except Exception:  # a broken profile must not stop the API from starting
            pass
    session.add(snapshot)
    await session.flush()
    return snapshot
