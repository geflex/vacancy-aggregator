"""Resume directions in the database (spec 031): «Сделать основным», deleting, renaming a
specialization. The profile and the variants change in one transaction."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.direction_ops import (
    DirectionError,
    Rewritten,
    VariantDoc,
    make_base,
    remove_direction,
)
from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.resolve import resolve
from vacancy_aggregator.db.models import CvFile, CvProfileVersion, CvSnapshot
from vacancy_aggregator.skills.registry import Registry, key

from .errors import CvError
from .profile import document_hash, get_profile, new_version
from .variants import Bases


@dataclass
class DirectionChange:
    """What an operation does: the variants it rewrites and those whose resume still changes."""

    rewritten: list[str]
    changed: list[str]


async def _docs(session: AsyncSession) -> tuple[Bases, dict[int, VariantDoc]]:
    bases = await Bases(session).load()
    docs: dict[int, VariantDoc] = {}
    for variant in bases.by_id.values():
        base = await bases.of(variant)
        at_root = variant.parent_id is None
        snapshot = base.snapshot.overrides if at_root and base.snapshot is not None else None
        docs[variant.id] = VariantDoc(
            own=variant.overrides,
            parent=variant.parent_id,
            base=snapshot or {},
            pinned=base.version is not None,
        )
    return bases, docs


def _chain_merged(vid: int, docs: dict[int, VariantDoc], own: dict[int, dict[str, Any]]) -> dict:
    chain = [vid]
    while (parent := docs[chain[-1]].parent) is not None and parent in docs and parent not in chain:
        chain.append(parent)
    return merge(docs[chain[-1]].base, *(own.get(i, docs[i].own) for i in reversed(chain)))


_DIRECTION = {"direction", "direction_title"}  # what deleting changes by design


async def _run(
    session: AsyncSession,
    registry: Registry,
    operation: Callable[[Profile, dict[int, VariantDoc]], Rewritten],
    dry_run: bool,
    version: int | None,
) -> DirectionChange:
    row = await get_profile(session)
    if version is not None and version != row.version:
        raise CvError(409, "профиль изменился после открытия страницы")
    profile = Profile.model_validate(row.document)
    bases, docs = await _docs(session)
    try:
        rewritten = operation(profile, docs)
    except DirectionError as exc:
        raise CvError(422, str(exc)) from exc
    today = date.today()
    changed = []
    for vid, doc in docs.items():
        if doc.pinned:
            continue
        before = resolve(profile, _chain_merged(vid, docs, {}), registry, today).cv
        after = resolve(
            rewritten.profile, _chain_merged(vid, docs, rewritten.variants), registry, today
        ).cv
        if before.model_dump(exclude=_DIRECTION) != after.model_dump(exclude=_DIRECTION):
            changed.append(bases.by_id[vid].name)
    names = [bases.by_id[vid].name for vid in rewritten.variants]
    if not dry_run:
        row.document = rewritten.profile.model_dump(mode="json")
        row.version += 1
        row.updated_at = func.now()
        for vid, own in rewritten.variants.items():
            variant = bases.by_id[vid]
            variant.overrides = clean(own)
            variant.updated_at = func.now()
        await session.flush()
        await new_version(session, row)
    return DirectionChange(rewritten=sorted(names), changed=sorted(changed))


async def make_base_direction(
    session: AsyncSession,
    registry: Registry,
    direction_id: str,
    *,
    dry_run: bool = False,
    version: int | None = None,
) -> DirectionChange:
    """Spec 031 §3.4."""
    return await _run(
        session, registry, lambda p, v: make_base(p, v, direction_id), dry_run, version
    )


async def delete_direction(
    session: AsyncSession,
    registry: Registry,
    direction_id: str,
    *,
    dry_run: bool = False,
    version: int | None = None,
) -> DirectionChange:
    """Spec 031 §3.6."""
    today = date.today()
    return await _run(
        session,
        registry,
        lambda p, v: remove_direction(p, v, direction_id, registry, today),
        dry_run,
        version,
    )


def _rename_in(document: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    directions = document.get("directions")
    if not directions:
        return document
    renamed = [
        {**d, "specialization": new} if key(d.get("specialization", "")) == key(old) else d
        for d in directions
    ]
    return {**document, "directions": renamed} if renamed != directions else document


async def rename_specialization(session: AsyncSession, old: str, new: str) -> None:
    """A registry specialization was renamed (spec 031 §7): the profile's directions, its
    versions, snapshots and files follow."""
    for version in await session.scalars(select(CvProfileVersion)):
        renamed = _rename_in(version.document, old, new)
        if renamed is not version.document:
            version.document = renamed
            version.document_hash = document_hash(renamed)
    for table in (CvSnapshot, CvFile):
        await session.execute(
            update(table).where(func.lower(table.direction) == old.casefold()).values(direction=new)
        )
    row = await get_profile(session)
    renamed_profile = _rename_in(row.document, old, new)
    if renamed_profile is not row.document:
        row.document = renamed_profile
        row.version += 1
        await session.flush()
        await new_version(session, row)
    await session.flush()
