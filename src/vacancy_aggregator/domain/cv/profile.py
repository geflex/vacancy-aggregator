"""The profile and its versions (spec 009 §4; 017 §3)."""

import hashlib
import json
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.db.models import (
    CvProfile,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
)

from .errors import CvError, parse_profile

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
