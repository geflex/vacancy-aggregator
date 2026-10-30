"""Resumes in the database: the profile, variants and their chains (spec 009 §4, §9)."""

from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.model import Profile, clean, merge
from vacancy_aggregator.cv.refs import rename_in_overrides, rename_in_profile
from vacancy_aggregator.cv.resolve import Resolution, resolve
from vacancy_aggregator.db.models import CvProfile, CvVariant, Vacancy
from vacancy_aggregator.skills.registry import Registry


class CvError(Exception):
    """`status` is the HTTP status for the API; `errors` — validation details."""

    def __init__(self, status: int, message: str, errors: list[str] | None = None) -> None:
        self.status = status
        self.errors = errors or []
        super().__init__(message)


def _validation(what: str, exc: ValidationError) -> CvError:
    errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    return CvError(422, f"{what}: ошибки валидации", errors)


def parse_profile(document: dict[str, Any]) -> Profile:
    try:
        return Profile.model_validate(document)
    except ValidationError as exc:
        raise _validation("профиль", exc) from exc


def clean_overrides(overrides: dict[str, Any]) -> dict[str, Any]:
    try:
        return clean(overrides)
    except ValidationError as exc:
        raise _validation("переопределения", exc) from exc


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
    await session.refresh(row)
    return row


# --- variants ------------------------------------------------------------------------------------


async def get_variant(session: AsyncSession, variant_id: int) -> CvVariant:
    variant = await session.get(CvVariant, variant_id)
    if variant is None:
        raise CvError(404, "вариант резюме не найден")
    return variant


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


async def _check_parent(session: AsyncSession, variant_id: int | None, parent_id: int) -> None:
    by_id = {v.id: v for v in await all_variants(session)}
    if parent_id not in by_id:
        raise CvError(422, "родительский вариант не найден")
    if variant_id is not None and any(
        v.id == variant_id for v in chain_of(by_id[parent_id], by_id)
    ):
        raise CvError(422, "цикл наследования: родитель — наследник этого варианта")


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
) -> CvVariant:
    if not name.strip():
        raise CvError(422, "название варианта обязательно")
    if parent_id is not None:
        await _check_parent(session, None, parent_id)
    if vacancy_id is not None:
        await _check_vacancy(session, vacancy_id)
    variant = CvVariant(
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
) -> CvVariant:
    variant = await get_variant(session, variant_id)
    if name is not None:
        if not name.strip():
            raise CvError(422, "название варианта обязательно")
        variant.name = name.strip()
    if overrides is not None:
        variant.overrides = clean_overrides(overrides)
    if detach:  # everything inherited becomes the variant's own (spec §4.1)
        by_id = {v.id: v for v in await all_variants(session)}
        variant.overrides = clean(merge(*(v.overrides for v in chain_of(variant, by_id))))
        variant.parent_id = None
    elif parent_id is not _UNSET and parent_id != variant.parent_id:
        if parent_id is not None:
            await _check_parent(session, variant.id, parent_id)
        variant.parent_id = parent_id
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
    variant = await get_variant(session, variant_id)
    children = await session.scalars(select(CvVariant).where(CvVariant.parent_id == variant.id))
    for child in children:
        child.overrides = clean(merge(variant.overrides, child.overrides))
        child.parent_id = variant.parent_id
        child.updated_at = func.now()
    await session.flush()
    await session.delete(variant)
    await session.flush()


async def resolve_variant(
    session: AsyncSession, variant: CvVariant, registry: Registry, today: date | None = None
) -> tuple[Profile, dict[str, Any], Resolution]:
    """The profile, the merged overrides of the chain and the resolved resume."""
    profile = Profile.model_validate((await get_profile(session)).document)
    by_id = {v.id: v for v in await all_variants(session)}
    merged = merge(*(v.overrides for v in chain_of(by_id.get(variant.id, variant), by_id)))
    return profile, merged, resolve(profile, merged, registry, today or date.today())


# --- skills, export -----------------------------------------------------------------------------


async def rename_skill(session: AsyncSession, old: str, new: str) -> None:
    """A registry skill was renamed: its references in the profile and variants follow."""
    row = await get_profile(session)
    document = rename_in_profile(row.document, old, new)
    if document != row.document:
        row.document = document
        row.version += 1
    for variant in await all_variants(session):
        overrides = rename_in_overrides(variant.overrides, old, new)
        if overrides != variant.overrides:
            variant.overrides = overrides
    await session.flush()


async def export_all(session: AsyncSession) -> dict[str, Any]:
    return {
        "profile": (await get_profile(session)).document,
        "variants": [
            {
                "id": v.id,
                "name": v.name,
                "parent_id": v.parent_id,
                "vacancy_id": v.vacancy_id,
                "overrides": v.overrides,
            }
            for v in await all_variants(session)
        ],
    }


async def import_all(session: AsyncSession, data: dict[str, Any]) -> None:
    """Replaces the profile and every variant; ids are reassigned, parents follow; a vacancy
    that does not exist here is dropped. Snapshots in applications stay (their link is reset)."""
    profile = parse_profile(data.get("profile") or {})
    variants = data.get("variants") or []
    known = {v.get("id") for v in variants}
    for v in variants:
        if not isinstance(v, dict) or not str(v.get("name") or "").strip():
            raise CvError(422, "импорт: у варианта нет названия")
        if v.get("parent_id") is not None and v["parent_id"] not in known:
            raise CvError(
                422, f"импорт: родитель {v['parent_id']} варианта «{v['name']}» не найден"
            )
        clean_overrides(v.get("overrides") or {})

    row = await get_profile(session)
    row.document = profile.model_dump(mode="json")
    row.version += 1
    await session.execute(update(CvVariant).values(parent_id=None))
    for old in await all_variants(session):
        await session.delete(old)
    await session.flush()

    vacancy_ids = {v["vacancy_id"] for v in variants if isinstance(v.get("vacancy_id"), int)}
    existing = (
        set(await session.scalars(select(Vacancy.id).where(Vacancy.id.in_(vacancy_ids))))
        if vacancy_ids
        else set()
    )
    new_ids: dict[Any, int] = {}
    pending = list(variants)
    while pending:  # parents first
        ready = [v for v in pending if v.get("parent_id") is None or v["parent_id"] in new_ids]
        if not ready:
            raise CvError(422, "импорт: цикл наследования вариантов")
        for v in ready:
            created = CvVariant(
                name=str(v["name"]).strip(),
                parent_id=new_ids.get(v.get("parent_id")),
                vacancy_id=v.get("vacancy_id") if v.get("vacancy_id") in existing else None,
                overrides=clean(v.get("overrides") or {}),
            )
            session.add(created)
            await session.flush()
            new_ids[v.get("id")] = created.id
            pending.remove(v)
