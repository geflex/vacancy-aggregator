"""Lookups in the dictionaries (spec 025 §4.2): the model asks, the code searches.

Every dictionary is the values present in the database with their vacancy counts, read by fixed
queries under the role `va_analyst`; the registries add synonyms to search by and, for places,
the kind and the country. The model's query string is matched in Python and becomes neither SQL
nor a regex (§5 p. 6). Matching is pure and tested on its own.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal, get_args

from vacancy_aggregator.analyst.places import places_settings
from vacancy_aggregator.analyst.sandbox import Result, Sandbox
from vacancy_aggregator.places.registry import PlaceRegistry
from vacancy_aggregator.skills.registry import Registry, is_regex, key
from vacancy_aggregator.specializations.registry import SpecializationRegistry

Dictionary = Literal[
    "sources", "places", "skills", "specializations", "companies", "tags", "platform_fields"
]
DICTIONARIES: tuple[str, ...] = get_args(Dictionary)
# Values of the dictionaries are fewer; the cap only guards the connection.
FETCH_LIMIT = 100_000
TOP_VALUES = 5  # frequent values of a platform field
VALUE_CHARS = 80
SPELLINGS = 5  # spellings of a company shown


@dataclass(frozen=True)
class Registries:
    skills: Registry
    places: PlaceRegistry
    specializations: SpecializationRegistry


@dataclass(frozen=True)
class Item:
    row: list[Any]  # by the dictionary's columns
    names: tuple[str, ...]  # what the query is matched against: the value, then synonyms
    weight: int  # the sort order: more vacancies first


@dataclass(frozen=True)
class Found:
    columns: list[str]
    rows: list[list[Any]]
    total: int  # matched, before the limit

    def as_dict(self) -> dict[str, Any]:
        return {"columns": self.columns, "rows": self.rows, "total": self.total}


@lru_cache(maxsize=4096)
def _regex(synonym: str) -> re.Pattern[str] | None:
    try:
        return re.compile(synonym[1:-1])
    except re.error:
        return None


def matches(query: str, names: Iterable[str]) -> bool:
    """Case-insensitive substring of a name or a plain synonym; a regex synonym of a registry
    is tried on the query. An empty query matches everything."""
    q = key(query)
    if not q:
        return True
    for name in names:
        if is_regex(name):
            rx = _regex(name)
            if rx is not None and rx.search(query):
                return True
        elif q in key(name):
            return True
    return False


def search(columns: list[str], items: list[Item], query: str, limit: int) -> Found:
    """Matching items, an exact name first, then by vacancies; `limit` of them."""
    q = key(query)
    found = [i for i in items if matches(query, i.names)]
    found.sort(key=lambda i: (not q or key(i.names[0]) != q, -i.weight, key(i.names[0])))
    return Found(columns=columns, rows=[i.row for i in found[:limit]], total=len(found))


# --- the dictionaries: queries and how their rows become items -----------------------------------


@dataclass(frozen=True)
class Spec:
    columns: list[str]
    queries: list[str]
    build: Callable[[list[Result], Registries], list[Item]]
    places: bool = False  # the queries read `analyst.places`


def _counted(sql_value: str, view: str) -> str:
    return f"SELECT {sql_value}, count(DISTINCT vacancy_id) FROM {view} GROUP BY 1"


def _sources(results: list[Result], reg: Registries) -> list[Item]:
    return [
        Item([id_, platform, name, enabled, n], (name, id_), n)
        for id_, platform, name, enabled, n in results[0].rows
    ]


def _places(results: list[Result], reg: Registries) -> list[Item]:
    own = {r[0]: r[1] for r in results[0].rows}
    by_country = {r[0]: r[1] for r in results[1].rows}
    items, seen = [], set()
    for place in reg.places.places:
        n, total = own.get(place.name, 0), by_country.get(place.name)
        if not n and not total:
            continue
        seen.add(place.name)
        country = reg.places.country_of(place.name)
        row = [place.name, place.kind, country, n, total]
        items.append(Item(row, (place.name, *place.synonyms), max(n, total or 0)))
    for name, n in own.items():  # a value the registry no longer has
        if name not in seen:
            items.append(Item([name, None, None, n, None], (name,), n))
    return items


def _with_synonyms(synonyms: Callable[[str], tuple[str, ...]]) -> Callable[..., list[Item]]:
    def build(results: list[Result], reg: Registries) -> list[Item]:
        return [Item([v, n], (v, *synonyms(v)), n) for v, n in results[0].rows if v]

    return build


def _skill_synonyms(reg: Registries) -> Callable[[str], tuple[str, ...]]:
    def get(name: str) -> tuple[str, ...]:
        entry = reg.skills.entry(name)
        return entry.synonyms if entry else ()

    return get


def _skills(results: list[Result], reg: Registries) -> list[Item]:
    return _with_synonyms(_skill_synonyms(reg))(results, reg)


def _specializations(results: list[Result], reg: Registries) -> list[Item]:
    entries = {key(e.name): e for e in reg.specializations.entries}

    def get(name: str) -> tuple[str, ...]:
        entry = entries.get(key(name))
        return (*entry.synonyms, *entry.fallback) if entry else ()

    return _with_synonyms(get)(results, reg)


def _tags(results: list[Result], reg: Registries) -> list[Item]:
    return _with_synonyms(lambda _: ())(results, reg)


def _companies(results: list[Result], reg: Registries) -> list[Item]:
    names = {r[0]: r[1] for r in results[1].rows}
    groups: dict[Any, tuple[list[tuple[str, int]], int]] = {}
    for company_id, spelling, n in results[0].rows:
        group = company_id if company_id is not None else ("spelling", key(spelling))
        spellings, total = groups.get(group, ([], 0))
        spellings.append((spelling, n))
        groups[group] = (spellings, total + n)
    items = []
    for group, (spellings, total) in groups.items():
        spellings.sort(key=lambda s: -s[1])
        company_id = group if isinstance(group, int) else None
        name = names.get(company_id) if company_id is not None else None
        name = name or spellings[0][0]
        shown = ", ".join(s for s, _ in spellings[:SPELLINGS] if s != name)
        more = len(spellings) - SPELLINGS
        if more > 0:
            shown += f" (+{more})"
        items.append(
            Item([company_id, name, shown, total], (name, *(s for s, _ in spellings)), total)
        )
    return items


def _platform_fields(results: list[Result], reg: Registries) -> list[Item]:
    top: dict[str, list[str]] = {}
    for field, value, n in results[1].rows:
        top.setdefault(field, []).append(f"{value} ({n})")
    return [
        Item([field, n, distinct, "; ".join(top.get(field, []))], (field,), n)
        for field, n, distinct in results[0].rows
    ]


SPECS: dict[str, Spec] = {
    "sources": Spec(
        ["id", "platform", "name", "enabled", "vacancies"],
        [
            "SELECT s.id, s.platform, s.name, s.enabled, count(v.id) FROM sources s"
            " LEFT JOIN vacancies v ON v.source_id = s.id GROUP BY 1, 2, 3, 4"
        ],
        _sources,
    ),
    "places": Spec(
        ["place", "kind", "country", "vacancies", "vacancies_with_cities"],
        [
            _counted("place", "vacancy_places"),
            "SELECT p.country, count(DISTINCT vp.vacancy_id) FROM vacancy_places vp"
            " JOIN places p ON p.place = vp.place WHERE p.country IS NOT NULL GROUP BY 1",
        ],
        _places,
        places=True,
    ),
    "skills": Spec(["skill", "vacancies"], [_counted("skill", "vacancy_skills")], _skills),
    "specializations": Spec(
        ["specialization", "vacancies"],
        [_counted("specialization", "vacancy_specializations")],
        _specializations,
    ),
    "companies": Spec(
        ["company_id", "name", "spellings", "vacancies"],
        [
            "SELECT company_id, company, count(*) FROM vacancies"
            " WHERE company IS NOT NULL AND company <> '' GROUP BY 1, 2",
            "SELECT id, name FROM companies",
        ],
        _companies,
    ),
    "tags": Spec(["tag", "vacancies"], [_counted("tag", "vacancy_tags")], _tags),
    "platform_fields": Spec(
        ["field", "vacancies", "distinct_values", "top_values"],
        [
            "SELECT field, count(DISTINCT vacancy_id), count(DISTINCT value_text)"
            " FROM vacancy_platform_fields GROUP BY 1",
            f"SELECT field, left(value_text, {VALUE_CHARS}), n FROM ("
            " SELECT field, value_text, count(*) AS n,"
            " row_number() OVER (PARTITION BY field ORDER BY count(*) DESC, value_text) AS r"
            " FROM vacancy_platform_fields GROUP BY 1, 2) x"
            f" WHERE r <= {TOP_VALUES} ORDER BY 1, 3 DESC",
        ],
        _platform_fields,
    ),
}


async def lookup(
    sandbox: Sandbox, registries: Registries, dictionary: str, query: str, limit: int
) -> Found:
    spec = SPECS[dictionary]
    settings = places_settings(registries.places, frozenset({"places"})) if spec.places else {}
    results = await sandbox.run_many(spec.queries, settings, row_limit=FETCH_LIMIT)
    return search(spec.columns, spec.build(results, registries), query, limit)


def describe_found(dictionary: str, query: str, found: Found) -> str:
    """The lookup's result for the model: a table, as written in the database."""
    asked = f"«{query}»" if query.strip() else "без запроса (самые частые)"
    if not found.total:
        return (
            f"{dictionary}, {asked}: ничего не найдено — такого значения в базе нет."
            " Попробуй другое написание или часть слова."
        )
    head = f"{dictionary}, {asked}: найдено {found.total}"
    if len(found.rows) < found.total:
        head += f", показаны первые {len(found.rows)}"
    lines = [head + ".", " | ".join(found.columns)]
    lines += [" | ".join("" if v is None else str(v) for v in row) for row in found.rows]
    return "\n".join(lines)
