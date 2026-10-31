"""The skills registry from the UI (spec 007 §4, §5)."""

from collections import Counter, defaultdict

from fastapi import APIRouter, HTTPException
from sqlalchemy import case, column, func, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import (
    CategoriesWrite,
    CategoryIn,
    SkillIn,
    SkillOut,
    SkillsOut,
    SkillWrite,
    UnknownSkill,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.cv import rename_skill
from vacancy_aggregator.domain.vacancies import extraction_version, skills_stale
from vacancy_aggregator.skills import Registry, RegistryError, SkillEntry, SkillStore
from vacancy_aggregator.skills.registry import key, parse_category, parse_entry
from vacancy_aggregator.skills.store import SkillNotFound
from vacancy_aggregator.specializations import SpecializationStore

router = APIRouter(tags=["skills"])


def _invalid(exc: RegistryError) -> HTTPException:
    return HTTPException(422, {"message": "skills.yaml не сохранён", "errors": exc.errors})


def _stale() -> HTTPException:
    return HTTPException(
        409,
        {
            "message": "skills.yaml изменился после открытия страницы",
            "errors": ["Загрузите реестр заново и повторите правку."],
            "stale": True,
        },
    )


def _entry(skill: SkillIn) -> SkillEntry:
    try:
        return parse_entry(skill.model_dump())
    except RegistryError as exc:
        raise _invalid(exc) from exc


async def _out(
    session: SessionDep, store: SkillStore, specializations: SpecializationStore
) -> SkillsOut:
    registry = store.load()
    skills = Vacancy.effective_metadata["skills"]
    element = func.jsonb_array_elements(
        case((func.jsonb_typeof(skills) == "array", skills), else_=literal_column("'[]'::jsonb"))
    ).table_valued(column("value", JSONB))
    name = func.lower(func.btrim(element.c.value["name"].astext))
    counts = dict(
        (
            await session.execute(
                select(name, func.count(func.distinct(Vacancy.id)))
                .select_from(Vacancy)
                .join(element, literal_column("true"))
                .group_by(name)
            )
        ).all()
    )
    total = await session.scalar(select(func.count()).select_from(Vacancy)) or 0
    version = extraction_version(registry, specializations.load())
    stale = await session.scalar(
        select(func.count()).select_from(Vacancy).where(skills_stale(version))
    )
    return SkillsOut(
        skills=[
            SkillOut(**e.as_dict(), vacancies=counts.get(key(e.name), 0)) for e in registry.entries
        ],
        categories=[CategoryIn(**c.as_dict()) for c in registry.categories],
        version=store.version(),
        path=str(store.path),
        errors=store.errors,
        stale=stale or 0,
        total=total,
    )


async def _edit(
    session: SessionDep,
    store: SkillStore,
    specializations: SpecializationStore,
    version: str | None,
    edit,
) -> SkillsOut:
    try:
        store.check_version(version)
        edit()
    except StaleConfigError as exc:
        raise _stale() from exc
    except SkillNotFound as exc:
        raise HTTPException(404, "навык не найден") from exc
    except RegistryError as exc:
        raise _invalid(exc) from exc
    return await _out(session, store, specializations)


@router.get("/skills", response_model=SkillsOut)
async def get_skills(
    session: SessionDep, store: SkillStoreDep, specs: SpecializationStoreDep
) -> SkillsOut:
    return await _out(session, store, specs)


@router.post("/skills", response_model=SkillsOut)
async def add_skill(
    session: SessionDep, store: SkillStoreDep, specs: SpecializationStoreDep, body: SkillWrite
) -> SkillsOut:
    entry = _entry(body.skill)
    return await _edit(session, store, specs, body.version, lambda: store.add(entry))


@router.put("/skills/{name}", response_model=SkillsOut)
async def update_skill(
    session: SessionDep,
    store: SkillStoreDep,
    specs: SpecializationStoreDep,
    name: str,
    body: SkillWrite,
) -> SkillsOut:
    entry = _entry(body.skill)
    out = await _edit(session, store, specs, body.version, lambda: store.update(name, entry))
    if entry.name != name:
        await rename_skill(session, name, entry.name)  # the resumes follow (spec 009 §3.4)
    return out


@router.put("/skill-categories", response_model=SkillsOut)
async def set_categories(
    session: SessionDep, store: SkillStoreDep, specs: SpecializationStoreDep, body: CategoriesWrite
) -> SkillsOut:
    try:
        categories = [parse_category(c.model_dump()) for c in body.categories]
    except RegistryError as exc:
        raise _invalid(exc) from exc
    return await _edit(
        session, store, specs, body.version, lambda: store.set_categories(categories, body.renames)
    )


@router.delete("/skills/{name}", response_model=SkillsOut)
async def delete_skill(
    session: SessionDep,
    store: SkillStoreDep,
    specs: SpecializationStoreDep,
    name: str,
    version: str | None = None,
) -> SkillsOut:
    return await _edit(session, store, specs, version, lambda: store.delete(name))


def unknown_skills(registry: Registry, platform_skills: list[list[str]]) -> list[UnknownSkill]:
    """Platform names the registry does not know, by the number of vacancies (spec 007 §4);
    the most frequent spelling is shown."""
    vacancies: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for names in platform_skills:
        seen = set()
        for name in names:
            name = " ".join(str(name).split())
            k = key(name)
            if not name or k in seen or registry.canonical(name) is not None:
                continue
            seen.add(k)
            vacancies[k] += 1
            spellings[k][name] += 1
    return [
        UnknownSkill(name=spellings[k].most_common(1)[0][0], vacancies=n)
        for k, n in sorted(vacancies.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


@router.get("/skills/unknown", response_model=list[UnknownSkill])
async def get_unknown_skills(session: SessionDep, store: SkillStoreDep) -> list[UnknownSkill]:
    rows = await session.scalars(
        select(Vacancy.platform_skills).where(Vacancy.platform_skills.is_not(None))
    )
    return unknown_skills(store.load(), [r for r in rows if isinstance(r, list)])
