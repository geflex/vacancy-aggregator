"""The legacy top-level `show_projects` moved onto companies (spec 010 §5)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.projects import expand_show_projects
from vacancy_aggregator.db.models import CvProfileVersion, CvSnapshot

from .profile import get_profile
from .variants import all_variants, chain_of


def _has(layer: dict[str, Any]) -> bool:
    return "show_projects" in layer


async def move_show_projects(session: AsyncSession) -> int:
    """Every variant's and snapshot base's legacy top-level `show_projects` → the companies'
    (spec 010 §5): each company of the profile the variant is built against gets the same value,
    the top-level key is dropped. The transformation is exact (the same resume). Idempotent;
    returns how many documents were rewritten; 0 — none had it."""
    row = await get_profile(session)
    versions = {v.id: v for v in await session.scalars(select(CvProfileVersion))}
    variants = {v.id: v for v in await all_variants(session)}
    snapshots = {
        s.id: s
        for s in await session.scalars(select(CvSnapshot).where(CvSnapshot.overrides.is_not(None)))
    }
    if not (
        any(_has(v.overrides or {}) for v in variants.values())
        or any(_has(s.overrides or {}) for s in snapshots.values())
    ):
        return 0

    def companies_of(version_id: int | None) -> list[str]:
        version = versions.get(version_id) if version_id is not None else None
        document = version.document if version is not None else row.document
        return [c.id for c in Profile.model_validate(document).companies]

    done = 0
    for snapshot in snapshots.values():
        assert snapshot.overrides is not None
        if _has(snapshot.overrides):
            snapshot.overrides = expand_show_projects(
                snapshot.overrides, companies_of(snapshot.profile_version_id)
            )
            done += 1
    for variant in variants.values():
        if not _has(variant.overrides or {}):
            continue
        root = chain_of(variant, variants)[0]
        variant.overrides = expand_show_projects(
            variant.overrides, companies_of(root.profile_version_id)
        )
        done += 1
    await session.flush()
    return done
