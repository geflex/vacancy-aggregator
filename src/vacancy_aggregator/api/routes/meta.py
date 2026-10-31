"""Field catalog, filter facets (spec §8.2), the extractor on a fragment (spec 008 §7)."""

import time

from fastapi import APIRouter
from sqlalchemy import case, func, literal_column, select

from vacancy_aggregator.api.deps import SessionDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import ExtractIn, ExtractOut, Facets, FieldOut, MentionOut
from vacancy_aggregator.db.models import Vacancy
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
FACET_LIMIT = 200
UNLIMITED_FACETS = ("company",)
_CACHE: dict[str | None, tuple[float, Facets]] = {}
_CACHE_TTL_S = 60


@router.get("/metadata/fields", response_model=list[FieldOut])
async def fields(specializations: SpecializationStoreDep) -> list[FieldOut]:
    suggestions = {"specialization": specializations.load().names}  # spec 012 §4.3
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
        node = Vacancy.effective_metadata[key]
        if key == "skills":  # [{"name": ...}] -> names
            node = func.jsonb_path_query_array(node, literal_column("'$[*].name'"))
        elements = func.jsonb_array_elements_text(
            case((func.jsonb_typeof(node) == "array", node), else_=func.jsonb_build_array(node))
        ).table_valued("value")
        value = func.btrim(elements.c.value) if key == "company" else elements.c.value
        stmt = (
            select(value, func.count())
            .select_from(Vacancy)
            .join(elements, literal_column("true"))
            .where(*where, Vacancy.effective_metadata.has_key(key))
            .group_by(value)
            .order_by(func.count().desc(), value)
        )
        if key not in UNLIMITED_FACETS:  # the company filter lists every company (spec §8.2)
            stmt = stmt.limit(FACET_LIMIT)
        values[key] = [(v, n) for v, n in (await session.execute(stmt)).all() if v]
    extra_keys = sorted(
        k
        for k in await session.scalars(
            select(func.jsonb_object_keys(Vacancy.effective_metadata)).where(*where).distinct()
        )
        if k not in FIELDS
    )
    result = Facets(values=values, extra_keys=extra_keys)
    _CACHE[source_id] = (time.monotonic(), result)
    return result


@router.post("/extract", response_model=ExtractOut)
async def extract(body: ExtractIn) -> ExtractOut:
    """Nothing is saved: metadata found in the text and where its values are mentioned."""
    return ExtractOut(
        metadata=extract_metadata(body.text),
        mentions=[MentionOut(**vars(m)) for m in find_mentions(body.text)],
    )
