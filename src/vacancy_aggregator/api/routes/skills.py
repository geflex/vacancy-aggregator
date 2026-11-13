"""The skills registry from the UI (spec 007 §4, §5)."""

from collections import Counter, defaultdict

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import (
    SkillIn,
    SkillOut,
    SkillsOut,
    SkillWrite,
    UnknownSkill,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.domain import skills as domain
from vacancy_aggregator.domain.cv import rename_skill
from vacancy_aggregator.domain.vacancies import extraction_version
from vacancy_aggregator.skills import Registry, RegistryError, SkillEntry, SkillStore
from vacancy_aggregator.skills.registry import key, parse_entry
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
    counts = await domain.skill_counts(session)
    version = extraction_version(registry, specializations.load())
    total, stale = await domain.vacancy_counts(session, version)
    return SkillsOut(
        skills=[
            SkillOut(**e.as_dict(), vacancies=counts.get(key(e.name), 0)) for e in registry.entries
        ],
        version=store.version(),
        path=str(store.path),
        errors=store.errors,
        stale=stale,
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


@router.put("/skills/{name:path}", response_model=SkillsOut)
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


@router.delete("/skills/{name:path}", response_model=SkillsOut)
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
    return unknown_skills(store.load(), await domain.platform_skill_lists(session))
