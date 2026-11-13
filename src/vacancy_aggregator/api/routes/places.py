"""The places registry from the UI (spec 022 §4.3, §5)."""

from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import (
    PlaceStoreDep,
    SessionDep,
    SkillStoreDep,
    SpecializationStoreDep,
)
from vacancy_aggregator.api.routes.meta import place_facet
from vacancy_aggregator.api.schemas import (
    PlaceCityOut,
    PlaceCountryOut,
    PlaceIgnoreAdd,
    PlaceIgnoreIn,
    PlaceIn,
    PlaceRegionOut,
    PlacesOut,
    PlaceSynonymIn,
    PlaceWrite,
    UnmatchedLocation,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.domain import places as domain
from vacancy_aggregator.domain.skills import vacancy_counts
from vacancy_aggregator.domain.vacancies import extraction_version
from vacancy_aggregator.places import PlaceNotFound, PlaceRegistry, PlaceStore
from vacancy_aggregator.places.registry import City, Country, Region, parse_places
from vacancy_aggregator.skills import RegistryError, SkillStore
from vacancy_aggregator.skills.registry import key
from vacancy_aggregator.specializations import SpecializationStore

router = APIRouter(tags=["places"])


def _invalid(exc: RegistryError) -> HTTPException:
    return HTTPException(422, {"message": "places.yaml не сохранён", "errors": exc.errors})


def _stale() -> HTTPException:
    return HTTPException(
        409,
        {
            "message": "places.yaml изменился после открытия страницы",
            "errors": ["Загрузите реестр заново и повторите правку."],
            "stale": True,
        },
    )


def _entry(body: PlaceIn) -> Country | Region | City:
    """The node by the registry's own parsing (names, synonyms, regexes, the code)."""
    data: dict[str, Any] = {"name": body.name, "synonyms": body.synonyms}
    try:
        match body.kind:
            case "country":
                if body.code:
                    data["code"] = body.code.strip().upper()
                return parse_places({"countries": [data]}).countries[0]
            case "region":
                return parse_places({"regions": [data]}).regions[0]
            case _:
                if not body.country:
                    raise RegistryError(["город: не выбрана страна"])
                country = {"name": body.country, "cities": [data]}
                return parse_places({"countries": [country]}).countries[0].cities[0]
    except RegistryError as exc:
        raise _invalid(exc) from exc


async def _out(
    session: SessionDep,
    store: PlaceStore,
    skills: SkillStore,
    specializations: SpecializationStore,
) -> PlacesOut:
    registry = store.load()
    counts = {key(n): c for n, c in await place_facet(session, [], registry)}
    version = extraction_version(skills.load(), specializations.load(), registry)
    total, stale = await vacancy_counts(session, version)
    return PlacesOut(
        countries=[
            PlaceCountryOut(
                name=c.name,
                code=c.code,
                synonyms=list(c.synonyms),
                vacancies=counts.get(key(c.name), 0),
                cities=[
                    PlaceCityOut(
                        name=city.name,
                        synonyms=list(city.synonyms),
                        vacancies=counts.get(key(city.name), 0),
                    )
                    for city in c.cities
                ],
            )
            for c in registry.countries
        ],
        regions=[
            PlaceRegionOut(
                name=r.name, synonyms=list(r.synonyms), vacancies=counts.get(key(r.name), 0)
            )
            for r in registry.regions
        ],
        ignore=list(registry.ignore),
        version=store.version(),
        path=str(store.path),
        errors=store.errors,
        stale=stale,
        total=total,
    )


async def _edit(
    session: SessionDep,
    store: PlaceStore,
    skills: SkillStore,
    specializations: SpecializationStore,
    version: str | None,
    edit: Callable[[], PlaceRegistry],
) -> PlacesOut:
    try:
        store.check_version(version)
        edit()
    except StaleConfigError as exc:
        raise _stale() from exc
    except PlaceNotFound as exc:
        raise HTTPException(404, "место не найдено") from exc
    except RegistryError as exc:
        raise _invalid(exc) from exc
    return await _out(session, store, skills, specializations)


@router.get("/places", response_model=PlacesOut)
async def get_places(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
) -> PlacesOut:
    return await _out(session, store, skills, specializations)


@router.post("/places", response_model=PlacesOut)
async def add_place(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    body: PlaceWrite,
) -> PlacesOut:
    entry = _entry(body.place)
    return await _edit(
        session,
        store,
        skills,
        specializations,
        body.version,
        lambda: store.add(entry, body.place.country),
    )


@router.put("/places/ignore", response_model=PlacesOut)
async def set_ignore(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    body: PlaceIgnoreIn,
) -> PlacesOut:
    return await _edit(
        session, store, skills, specializations, body.version, lambda: store.set_ignore(body.ignore)
    )


@router.post("/places/ignore", response_model=PlacesOut)
async def add_ignore(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    body: PlaceIgnoreAdd,
) -> PlacesOut:
    """«Игнорировать» in «Нераспознанные локации»."""
    return await _edit(
        session, store, skills, specializations, body.version, lambda: store.add_ignore(body.text)
    )


@router.put("/places/{name:path}", response_model=PlacesOut)
async def update_place(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    name: str,
    body: PlaceWrite,
) -> PlacesOut:
    node = store.load().node(name)
    if node is None:
        raise HTTPException(404, "место не найдено")
    if node.kind != body.place.kind:
        raise HTTPException(422, {"message": "нельзя сменить вид места", "errors": []})
    if node.kind == "city" and not body.place.country:
        body.place.country = node.country
    entry = _entry(body.place)
    out = await _edit(
        session,
        store,
        skills,
        specializations,
        body.version,
        lambda: store.update_node(name, entry, body.place.country),
    )
    if key(node.name) != key(entry.name):
        await domain.rename_manual(session, node.name, entry.name)
    return out


@router.delete("/places/{name:path}", response_model=PlacesOut)
async def delete_place(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    name: str,
    version: str | None = None,
) -> PlacesOut:
    return await _edit(
        session, store, skills, specializations, version, lambda: store.delete_node(name)
    )


@router.post("/places/{name:path}/synonyms", response_model=PlacesOut)
async def add_synonym(
    session: SessionDep,
    store: PlaceStoreDep,
    skills: SkillStoreDep,
    specializations: SpecializationStoreDep,
    name: str,
    body: PlaceSynonymIn,
) -> PlacesOut:
    """«Добавить синонимом к …» in «Нераспознанные локации»."""
    if not body.synonym.strip():
        raise HTTPException(422, {"message": "пустой синоним", "errors": []})
    return await _edit(
        session,
        store,
        skills,
        specializations,
        body.version,
        lambda: store.add_synonym(name, body.synonym),
    )


def unmatched_locations(texts: list[str]) -> list[UnmatchedLocation]:
    """Grouped case-insensitively, by the number of vacancies; the most frequent spelling."""
    vacancies: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for text in texts:
        vacancies[key(text)] += 1
        spellings[key(text)][text] += 1
    return [
        UnmatchedLocation(text=spellings[k].most_common(1)[0][0], vacancies=n)
        for k, n in sorted(vacancies.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


@router.get("/places/unmatched", response_model=list[UnmatchedLocation])
async def get_unmatched(session: SessionDep, store: PlaceStoreDep) -> list[UnmatchedLocation]:
    return unmatched_locations(await domain.unmatched_texts(session, store.load()))
