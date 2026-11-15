"""Resumes without levels: the start step that rewrites the documents (spec 031 §5.3)."""

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.levels import (
    DEFAULT_LEVEL,
    overrides_have_level,
    profile_for_level,
    profile_has_levels,
)
from vacancy_aggregator.cv.levels_convert import Converter
from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.db.models import CvProfileVersion, CvSnapshot, CvVariant
from vacancy_aggregator.skills.registry import Registry

from .profile import document_hash, get_profile
from .variants import all_variants, chain_of


class LevelsCheckFailed(Exception):
    """A converted resume differs from the old one; nothing is written."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


def _profile_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return Profile.model_validate(profile_for_level(doc, DEFAULT_LEVEL)).model_dump(mode="json")


async def drop_levels(session: AsyncSession, registry: Registry, today: date | None = None) -> int:
    """The profile, its versions, the variants and the snapshot bases without levels, every
    resume as it was (spec 031 §5). Checked before writing: a difference raises
    `LevelsCheckFailed`. Returns how many documents were rewritten; 0 — nothing had levels."""
    today = today or date.today()
    row = await get_profile(session)
    versions = {v.id: v for v in await session.scalars(select(CvProfileVersion))}
    variants = {v.id: v for v in await all_variants(session)}
    snapshots = {
        s.id: s
        for s in await session.scalars(select(CvSnapshot).where(CvSnapshot.overrides.is_not(None)))
    }
    if not (
        profile_has_levels(row.document)
        or any(profile_has_levels(v.document) for v in versions.values())
        or any(overrides_have_level(v.overrides) for v in variants.values())
        or any(overrides_have_level(s.overrides or {}) for s in snapshots.values())
    ):
        return 0

    converters: dict[int | None, Converter] = {}

    def converter(version_id: int | None) -> Converter:
        """Over a version's document; None or a missing version — the current profile's."""
        key = version_id if version_id in versions else None
        if key not in converters:
            doc = versions[key].document if key is not None else row.document
            converters[key] = Converter(doc, registry, today)
        return converters[key]

    problems: list[str] = []
    new_snapshots: dict[int, dict[str, Any]] = {}
    for snapshot in snapshots.values():
        assert snapshot.overrides is not None
        conv = converter(snapshot.profile_version_id)
        [layer] = conv.convert([snapshot.overrides])
        problems += [
            f"снимок «{snapshot.name}»: {p}" for p in conv.check([snapshot.overrides], [layer])
        ]
        new_snapshots[snapshot.id] = layer

    new_variants: dict[int, dict[str, Any]] = {}
    for variant in variants.values():
        chain = chain_of(variant, variants)
        root = chain[0]
        old = [v.overrides for v in chain]
        fixed: list[dict[str, Any]] = []
        base = snapshots.get(root.parent_snapshot_id or 0)
        if base is not None:
            assert base.overrides is not None
            old.insert(0, base.overrides)
            fixed = [new_snapshots[base.id]]
        conv = converter(root.profile_version_id)
        new = conv.convert(old, fixed)
        problems += [f"вариант «{variant.name}»: {p}" for p in conv.check(old, new)]
        new_variants[variant.id] = new[-1]

    if problems:
        raise LevelsCheckFailed(problems)

    done = 0
    if profile_has_levels(row.document):
        row.document = _profile_doc(row.document)
        done += 1
    for version in versions.values():
        if profile_has_levels(version.document):
            version.document = _profile_doc(version.document)
            version.document_hash = document_hash(version.document)
            done += 1
    for variant_id, overrides in new_variants.items():
        row_variant: CvVariant = variants[variant_id]
        if overrides != row_variant.overrides:
            row_variant.overrides = overrides
            done += 1
    for snapshot_id, overrides in new_snapshots.items():
        if overrides != snapshots[snapshot_id].overrides:
            snapshots[snapshot_id].overrides = overrides
            done += 1
    await session.flush()
    return done
