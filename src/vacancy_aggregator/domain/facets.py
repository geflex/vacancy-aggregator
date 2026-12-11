"""Filter facets of the feed (spec 001 §8.2): values of each field with their vacancy counts."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Select, case, func, literal_column, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies.registry import company_text, vacancy_norm
from vacancy_aggregator.db.models import Company, CompanyName, Vacancy, VacancyGroup
from vacancy_aggregator.places import PlaceRegistry, current_places
from vacancy_aggregator.skills.registry import key as name_key

FACET_FIELDS = (
    "company",
    "place",
    "work_format",
    "remote_country",
    "employment",
    "seniority",
    "english_level",
    "language",
    "specialization",
    "skills",
    "tags",
    "contacts",
    "salary_currency",
)
FACET_LIMIT = 200
# But companies, skills, tags and contacts: the filter lists every one (spec §8.2).
UNLIMITED_FACETS = frozenset({"skills", "tags", "contacts"})
JSONB_FACET_FIELDS = tuple(k for k in FACET_FIELDS if k != "company")


@dataclass
class FacetValues:
    values: dict[str, list[tuple[str, int]]]
    extra_keys: list[str]
    companies: list[tuple[int, str, int]]


def position_visible():
    # TODO: consider replacing `position_hidden` with this func everywhere
    return Vacancy.group.has(VacancyGroup.hidden.is_(False))


def _facets_stmt(where: list[ColumnElement[bool]]) -> Select:
    """One pass over visible vacancies for every jsonb facet.

    `place` additionally carries vacancy ids: a city counts for its country too,
    and the same vacancy must not be counted twice (spec 022 §4.1).
    """
    each = func.jsonb_each(Vacancy.effective_metadata).table_valued("key", "value")
    node = case(
        (
            each.c.key == "skills",  # [{"name": ...}] -> names
            func.jsonb_path_query_array(each.c.value, literal_column("'$[*].name'")),
        ),
        (func.jsonb_typeof(each.c.value) == "array", each.c.value),
        else_=func.jsonb_build_array(each.c.value),
    )
    elements = func.jsonb_array_elements_text(node).table_valued("value")
    value = elements.c.value
    cnt = func.count().label("cnt")
    return (
        select(
            each.c.key.label("facet"),
            value,
            cnt,
            func.array_agg(Vacancy.id).filter(each.c.key == "place").label("ids"),
        )
        .select_from(Vacancy)
        .join(each, literal_column("true"))
        .join(elements, literal_column("true"))
        .where(*where, each.c.key.in_(JSONB_FACET_FIELDS))
        .group_by(each.c.key, value)
        .order_by(each.c.key, cnt.desc(), value)
    )


async def facets(session: AsyncSession, source_id: str | None = None) -> FacetValues:
    await session.execute(text("SET LOCAL jit = off"))
    await session.execute(text("SET LOCAL work_mem = '32MB'"))
    await session.execute(text("SET LOCAL max_parallel_workers_per_gather = 0"))
    where: list[ColumnElement[bool]] = [position_visible()]
    if source_id:
        where.append(Vacancy.source_id == source_id)

    rows = (await session.execute(_facets_stmt(where))).all()

    values = _split_facets(rows)
    values["place"] = _place_counts(
        ((value, ids) for facet, value, _cnt, ids in rows if facet == "place"),
        current_places(),
    )
    values["company"], companies = await _company_facets(session, where)

    return FacetValues(
        values={k: values.get(k, []) for k in FACET_FIELDS},  # keep the original order
        # TODO: extra_keys is empty because this functionality is not used, remove this
        # completely from the codebase and specs
        extra_keys=[],
        companies=companies,
    )


def _split_facets(rows: Sequence[Any]) -> dict[str, list[tuple[str, int]]]:
    """Rows are already ordered by (facet, count desc, value)."""
    values: dict[str, list[tuple[str, int]]] = {}
    for facet, value, cnt, _ids in rows:
        if facet == "place" or not value:
            continue
        bucket = values.setdefault(facet, [])
        if facet in UNLIMITED_FACETS or len(bucket) < FACET_LIMIT:
            bucket.append((value, cnt))
    return values


def _place_counts(
    rows: Iterable[tuple[str, Sequence[int]]], places: PlaceRegistry
) -> list[tuple[str, int]]:
    """Every node with its vacancies: a city's ones count for its country too;
    a name not in the registry — as it is."""
    vacancies: dict[str, set[int]] = {}
    names: dict[str, str] = {}
    for value, vacancy_ids in rows:
        if not value:
            continue
        node = places.node(value)
        found = [node.name] if node else [value]
        if node is not None and node.kind == "city" and node.country:
            found.append(node.country)
        for name in found:
            k = name_key(name)
            names.setdefault(k, name)
            vacancies.setdefault(k, set()).update(vacancy_ids)
    counts = [(names[k], len(ids)) for k, ids in vacancies.items()]
    return sorted(counts, key=lambda vn: (-vn[1], vn[0]))


async def _company_facets(
    session: AsyncSession, where: list[ColumnElement[bool]]
) -> tuple[list[tuple[str, int]], list[tuple[int, str, int]]]:
    """Both company views from a single scan: the registry companies for the feed
    filter (spec 021 §4.1) and the coalesced names for the facet list."""
    raw = func.btrim(company_text(Vacancy.effective_metadata))
    name = func.coalesce(Company.name, raw).label("name")
    stmt = (
        select(Company.id, name, func.count())
        .select_from(Vacancy)
        .outerjoin(CompanyName, CompanyName.norm == vacancy_norm())
        .outerjoin(Company, Company.id == CompanyName.company_id)
        .where(*where, vacancy_norm().is_not(None))
        .group_by(Company.id, name)
        .order_by(func.count().desc(), name)
    )
    rows = (await session.execute(stmt)).all()

    companies = [(cid, nm, c) for cid, nm, c in rows if cid is not None]

    by_name: dict[str, int] = {}
    for _cid, nm, c in rows:
        if nm:
            by_name[nm] = by_name.get(nm, 0) + c
    facet = sorted(by_name.items(), key=lambda vn: (-vn[1], vn[0]))
    return facet, companies


def _array_of(node: Any) -> Any:
    return case((func.jsonb_typeof(node) == "array", node), else_=func.jsonb_build_array(node))


def _place_rows_stmt() -> Select:
    """(place value, ids of its vacancies) — same shape as the place branch of _facets_stmt."""
    elements = func.jsonb_array_elements_text(
        _array_of(Vacancy.effective_metadata["place"])
    ).table_valued("value")
    return (
        select(elements.c.value, func.array_agg(Vacancy.id))
        .select_from(Vacancy)
        .join(elements, literal_column("true"))
        .where(Vacancy.effective_metadata.has_key("place"))
        .group_by(elements.c.value)
    )


async def place_facet(session: AsyncSession, places: PlaceRegistry) -> list[tuple[str, int]]:
    rows = (await session.execute(_place_rows_stmt())).all()
    return _place_counts(rows, places)
