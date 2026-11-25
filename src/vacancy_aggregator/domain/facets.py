"""Filter facets of the feed (spec 001 §8.2): values of each field with their vacancy counts."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, case, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies.registry import company_text, vacancy_norm
from vacancy_aggregator.db.models import Company, CompanyName, Vacancy
from vacancy_aggregator.domain.feed import position_hidden
from vacancy_aggregator.fields import FIELDS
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
# But companies, skills, tags and contacts: the filter lists every one (spec §8.2).
FACET_LIMIT = 200


@dataclass
class FacetValues:
    values: dict[str, list[tuple[str, int]]]
    extra_keys: list[str]
    companies: list[tuple[int, str, int]]


async def facets(session: AsyncSession, source_id: str | None = None) -> FacetValues:
    where: list[ColumnElement[bool]] = [position_hidden().is_(False)]
    if source_id:
        where.append(Vacancy.source_id == source_id)
    values: dict[str, list[tuple[str, int]]] = {}
    for key in FACET_FIELDS:
        if key == "company":  # canonical names of the registry (spec 021 §4.1)
            values[key] = await _company_facet(session, where)
            continue
        if key == "place":  # a country counts its cities' vacancies (spec 022 §4.1)
            values[key] = await place_facet(session, where, current_places())
            continue
        node = Vacancy.effective_metadata[key]
        if key == "skills":  # [{"name": ...}] -> names
            node = func.jsonb_path_query_array(node, literal_column("'$[*].name'"))
        elements = func.jsonb_array_elements_text(
            case((func.jsonb_typeof(node) == "array", node), else_=func.jsonb_build_array(node))
        ).table_valued("value")
        value = elements.c.value
        stmt = (
            select(value, func.count())
            .select_from(Vacancy)
            .join(elements, literal_column("true"))
            .where(*where, Vacancy.effective_metadata.has_key(key))
            .group_by(value)
            .order_by(func.count().desc(), value)
            .limit(None if key in ("skills", "tags", "contacts") else FACET_LIMIT)
        )
        values[key] = [(v, n) for v, n in (await session.execute(stmt)).all() if v]
    extra_keys = sorted(
        k
        for k in await session.scalars(
            select(func.jsonb_object_keys(Vacancy.effective_metadata)).where(*where).distinct()
        )
        if k not in FIELDS
    )
    return FacetValues(
        values=values, extra_keys=extra_keys, companies=await _companies(session, where)
    )


def _array_of(node: Any) -> Any:
    return case((func.jsonb_typeof(node) == "array", node), else_=func.jsonb_build_array(node))


async def place_facet(
    session: AsyncSession, where: list[Any], places: PlaceRegistry
) -> list[tuple[str, int]]:
    """Every node with its vacancies: a city's ones count for its country too; a name not in
    the registry — as it is."""
    elements = func.jsonb_array_elements_text(
        _array_of(Vacancy.effective_metadata["place"])
    ).table_valued("value")
    rows = await session.execute(
        select(Vacancy.id, elements.c.value)
        .select_from(Vacancy)
        .join(elements, literal_column("true"))
        .where(*where, Vacancy.effective_metadata.has_key("place"))
    )
    vacancies: dict[str, set[int]] = {}
    names: dict[str, str] = {}
    for vacancy_id, value in rows.all():
        if not value:
            continue
        node = places.node(value)
        found = [node.name] if node else [value]
        if node is not None and node.kind == "city" and node.country:
            found.append(node.country)
        for name in found:
            names.setdefault(name_key(name), name)
            vacancies.setdefault(name_key(name), set()).add(vacancy_id)
    counts = [(names[k], len(ids)) for k, ids in vacancies.items()]
    return sorted(counts, key=lambda vn: (-vn[1], vn[0]))


async def _company_facet(session: AsyncSession, where: list[Any]) -> list[tuple[str, int]]:
    """Every company with its vacancies; a spelling not in the registry yet — as it is."""
    raw = func.btrim(company_text(Vacancy.effective_metadata))
    name = func.coalesce(Company.name, raw).label("name")
    stmt = (
        select(name, func.count())
        .select_from(Vacancy)
        .outerjoin(CompanyName, CompanyName.norm == vacancy_norm())
        .outerjoin(Company, Company.id == CompanyName.company_id)
        .where(*where, vacancy_norm().is_not(None))
        .group_by(name)
        .order_by(func.count().desc(), name)
    )
    return [(v, n) for v, n in (await session.execute(stmt)).all() if v]


async def _companies(session: AsyncSession, where: list[Any]) -> list[tuple[int, str, int]]:
    """Companies of the registry with their vacancies, for the feed filter (spec 021 §4.1)."""
    stmt = (
        select(Company.id, Company.name, func.count())
        .select_from(Vacancy)
        .join(CompanyName, CompanyName.norm == vacancy_norm())
        .join(Company, Company.id == CompanyName.company_id)
        .where(*where)
        .group_by(Company.id, Company.name)
        .order_by(func.count().desc(), Company.name)
    )
    return [(i, n, c) for i, n, c in (await session.execute(stmt)).all()]
