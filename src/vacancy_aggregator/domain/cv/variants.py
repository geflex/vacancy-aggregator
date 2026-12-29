"""Resume variants, their chains and matches with vacancies (spec 009 §4; 011 §6)."""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.match import (
    Experience,
    Match,
    profile_experience,
    variant_experience,
)
from vacancy_aggregator.cv.model import Lang, Profile, clean, merge
from vacancy_aggregator.cv.resolve import Resolution, resolve
from vacancy_aggregator.db.models import (
    CvDocument,
    CvProfileVersion,
    CvSnapshot,
    CvVariant,
    ExternalCv,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain.cv.purpose import SpecializationChange
from vacancy_aggregator.skills.registry import Registry

from .errors import CvError, clean_overrides
from .profile import get_profile

# --- variants ------------------------------------------------------------------------------------


async def get_variant(
    session: AsyncSession, variant_id: int, *, for_update: bool = False
) -> CvVariant:
    variant = await session.get(CvVariant, variant_id, with_for_update=for_update)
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


async def _check_parent(session: AsyncSession, variant_id: int | None, parent_id: int) -> CvVariant:
    by_id = {v.id: v for v in await all_variants(session)}
    if parent_id not in by_id:
        raise CvError(422, "родительский вариант не найден")
    if variant_id is not None and any(
        v.id == variant_id for v in chain_of(by_id[parent_id], by_id)
    ):
        raise CvError(422, "цикл наследования: родитель — наследник этого варианта")
    return by_id[parent_id]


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
    purpose_source: CvVariant | CvSnapshot | None = None,
) -> CvVariant:
    if not name.strip():
        raise CvError(422, "название варианта обязательно")
    if parent_id is not None:
        parent = await _check_parent(session, None, parent_id)
        purpose_source = purpose_source or parent
    if vacancy_id is not None:
        await _check_vacancy(session, vacancy_id)
    variant = CvVariant(
        note=purpose_source.note if purpose_source else "",
        specializations=list(purpose_source.specializations) if purpose_source else [],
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
    specializations: SpecializationChange | None = None,
    note: str | None = None,
) -> CvVariant:
    variant = await get_variant(session, variant_id)
    if specializations is not None:
        specializations.apply(variant)
    if note is not None:
        variant.note = note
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
    variant = await get_variant(session, variant_id, for_update=True)
    if await session.scalar(
        select(ExternalCv.id).where(ExternalCv.variant_id == variant_id).limit(1)
    ):
        raise CvError(409, "Сначала снимите привязку варианта во всех внешних резюме")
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
    show_projects: bool | None = None,
    lang: Lang | None = None,
) -> tuple[Profile, dict[str, Any], Resolution]:
    """The profile it is built on, the merged overrides and the resolved resume.

    `show_projects` forces the project setting for every company — the text outputs pass `True`
    (spec 010 §4.1). `lang` builds it in another language than the variant's (spec 033 §4, §5)."""
    base = await (bases or Bases(session)).of(variant)
    merged = base.merged
    return (
        base.profile,
        merged,
        resolve(base.profile, merged, registry, today or date.today(), show_projects, lang),
    )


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
    snapshots: dict[int, Match | None] = field(default_factory=dict)  # spec 016 §8


async def cv_matches(
    session: AsyncSession, registry: Registry, skills: Any, floor: float
) -> CvMatches:
    """The profile, every variant, document and snapshot against a vacancy's skills (spec 011
    §6.6): the same score the feed shows when ranked by each of them, scored by the database in
    one query (§6.8). No experience — no score, as in the feed."""
    today = date.today()
    profile = Profile.model_validate((await get_profile(session)).document)
    bases = await Bases(session).load()
    variants: dict[int, Experience] = {}
    for variant in bases.by_id.values():
        base = await bases.of(variant)
        resolution = resolve(base.profile, base.merged, registry, today)
        variants[variant.id] = variant_experience(base.profile, resolution, registry, today)
    from vacancy_aggregator.domain import cv_documents, skill_match

    documents = {
        d.id: cv_documents.experience(d, registry)
        for d in await cv_documents.all_documents(session)
    }
    snapshots = {
        i: e or {} for i, e in await session.execute(select(CvSnapshot.id, CvSnapshot.experience))
    }
    mines = [
        profile_experience(profile, registry, today),
        *variants.values(),
        *documents.values(),
        *snapshots.values(),
    ]
    found = iter(await skill_match.score_against(session, skills, mines, floor))
    return CvMatches(
        profile=next(found),
        variants={k: next(found) for k in variants},
        documents={k: next(found) for k in documents},
        snapshots={k: next(found) for k in snapshots},
    )
