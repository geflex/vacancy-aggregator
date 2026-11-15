"""The specializations registry from the UI (spec 013 §4.2, §5)."""

from collections import Counter, defaultdict

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep, SkillStoreDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import (
    SpecializationIn,
    SpecializationOut,
    SpecializationsOut,
    SpecializationWrite,
    UnmatchedTitle,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.domain import specializations as domain
from vacancy_aggregator.domain.cv.directions import rename_specialization
from vacancy_aggregator.domain.skills import vacancy_counts
from vacancy_aggregator.domain.vacancies import extraction_version
from vacancy_aggregator.skills import RegistryError, SkillStore
from vacancy_aggregator.skills.registry import key
from vacancy_aggregator.specializations import (
    SpecializationEntry,
    SpecializationNotFound,
    SpecializationStore,
)
from vacancy_aggregator.specializations.registry import parse_specialization

router = APIRouter(tags=["specializations"])


def _invalid(exc: RegistryError) -> HTTPException:
    return HTTPException(422, {"message": "specializations.yaml не сохранён", "errors": exc.errors})


def _stale() -> HTTPException:
    return HTTPException(
        409,
        {
            "message": "specializations.yaml изменился после открытия страницы",
            "errors": ["Загрузите реестр заново и повторите правку."],
            "stale": True,
        },
    )


def _entry(body: SpecializationIn) -> SpecializationEntry:
    try:
        return parse_specialization(body.model_dump())
    except RegistryError as exc:
        raise _invalid(exc) from exc


async def _out(
    session: SessionDep, store: SpecializationStore, skills: SkillStore
) -> SpecializationsOut:
    registry = store.load()
    counts = await domain.specialization_counts(session)
    version = extraction_version(skills.load(), registry)
    total, stale = await vacancy_counts(session, version)
    return SpecializationsOut(
        specializations=[
            SpecializationOut(**e.as_dict(), vacancies=counts.get(key(e.name), 0))
            for e in registry.entries
        ],
        version=store.version(),
        path=str(store.path),
        errors=store.errors,
        stale=stale,
        total=total,
    )


async def _edit(
    session: SessionDep,
    store: SpecializationStore,
    skills: SkillStore,
    version: str | None,
    edit,
) -> SpecializationsOut:
    try:
        store.check_version(version)
        edit()
    except StaleConfigError as exc:
        raise _stale() from exc
    except SpecializationNotFound as exc:
        raise HTTPException(404, "специализация не найдена") from exc
    except RegistryError as exc:
        raise _invalid(exc) from exc
    return await _out(session, store, skills)


@router.get("/specializations", response_model=SpecializationsOut)
async def get_specializations(
    session: SessionDep, store: SpecializationStoreDep, skills: SkillStoreDep
) -> SpecializationsOut:
    return await _out(session, store, skills)


@router.post("/specializations", response_model=SpecializationsOut)
async def add_specialization(
    session: SessionDep,
    store: SpecializationStoreDep,
    skills: SkillStoreDep,
    body: SpecializationWrite,
) -> SpecializationsOut:
    entry = _entry(body.specialization)
    return await _edit(session, store, skills, body.version, lambda: store.add(entry))


@router.put("/specializations/{name:path}", response_model=SpecializationsOut)
async def update_specialization(
    session: SessionDep,
    store: SpecializationStoreDep,
    skills: SkillStoreDep,
    name: str,
    body: SpecializationWrite,
) -> SpecializationsOut:
    entry = _entry(body.specialization)
    out = await _edit(session, store, skills, body.version, lambda: store.update(name, entry))
    if entry.name != name:
        await rename_specialization(session, name, entry.name)  # resume directions (spec 031)
    return out


@router.delete("/specializations/{name:path}", response_model=SpecializationsOut)
async def delete_specialization(
    session: SessionDep,
    store: SpecializationStoreDep,
    skills: SkillStoreDep,
    name: str,
    version: str | None = None,
) -> SpecializationsOut:
    return await _edit(session, store, skills, version, lambda: store.delete(name))


def unmatched_titles(titles: list[str]) -> list[UnmatchedTitle]:
    """Titles grouped case-insensitively, by the number of vacancies (spec 013 §4.2); the most
    frequent spelling is shown."""
    vacancies: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for title in titles:
        title = " ".join(title.split())
        if not title:
            continue
        vacancies[key(title)] += 1
        spellings[key(title)][title] += 1
    return [
        UnmatchedTitle(title=spellings[k].most_common(1)[0][0], vacancies=n)
        for k, n in sorted(vacancies.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


@router.get("/specializations/unmatched", response_model=list[UnmatchedTitle])
async def get_unmatched(session: SessionDep) -> list[UnmatchedTitle]:
    return unmatched_titles(await domain.titles_without_specialization(session))
