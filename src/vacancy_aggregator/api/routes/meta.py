"""Field catalog, filter facets (spec §8.2), the extractor on a fragment (spec 008 §7)."""

import time
from typing import Any

from fastapi import APIRouter
from sqlalchemy import case, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.api.deps import SessionDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import ExtractIn, ExtractOut, Facets, FieldOut, MentionOut
from vacancy_aggregator.companies.registry import company_text, vacancy_norm
from vacancy_aggregator.db.models import Company, CompanyName, Vacancy
from vacancy_aggregator.domain.feed import position_hidden
from vacancy_aggregator.domain.fields import FIELDS
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.extract.mentions import find_mentions

router = APIRouter(tags=["metadata"])

FACET_FIELDS = (
    "company",
    "location",
    "work_format",
    "employment",
    "seniority",
    "english_level",
    "specialization",
    "skills",
    "tags",
    "salary_currency",
)
FACET_LIMIT = 200  # but companies: the filter lists every one (spec §8.2)
_CACHE: dict[str | None, tuple[float, Facets]] = {}
_CACHE_TTL_S = 60


@router.get("/metadata/fields", response_model=list[FieldOut])
async def fields(specializations: SpecializationStoreDep) -> list[FieldOut]:
    suggestions = {"specialization": specializations.load().names}  # spec 013 §4.3
    return [
        FieldOut(
            name=f.name, type=f.type, label=f.label, values=suggestions.get(f.name, list(f.values))
        )
        for f in FIELDS.values()
    ]


@router.get("/metadata/facets", response_model=Facets)
async def facets(session: SessionDep, source_id: str | None = None) -> Facets:
    cached = _CACHE.get(source_id)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL_S:
        return cached[1]
    where = [position_hidden().is_(False)]
    if source_id:
        where.append(Vacancy.source_id == source_id)
    values: dict[str, list[tuple[str, int]]] = {}
    for key in FACET_FIELDS:
        if key == "company":  # canonical names of the registry (spec 021 §4.1)
            values[key] = await _company_facet(session, where)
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
            .limit(FACET_LIMIT)
        )
        values[key] = [(v, n) for v, n in (await session.execute(stmt)).all() if v]
    extra_keys = sorted(
        k
        for k in await session.scalars(
            select(func.jsonb_object_keys(Vacancy.effective_metadata)).where(*where).distinct()
        )
        if k not in FIELDS
    )
    result = Facets(
        values=values, extra_keys=extra_keys, companies=await _companies(session, where)
    )
    _CACHE[source_id] = (time.monotonic(), result)
    return result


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


@router.post("/extract", response_model=ExtractOut)
async def extract(body: ExtractIn) -> ExtractOut:
    """Nothing is saved: metadata found in the text and where its values are mentioned."""
    return ExtractOut(
        metadata=extract_metadata(body.text),
        mentions=[MentionOut(**vars(m)) for m in find_mentions(body.text)],
    )
