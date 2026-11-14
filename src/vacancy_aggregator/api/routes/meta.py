"""Field catalog, filter facets (spec §8.2), the extractor on a fragment (spec 008 §7)."""

import time

from fastapi import APIRouter

from vacancy_aggregator.api.deps import PlaceStoreDep, SessionDep, SpecializationStoreDep
from vacancy_aggregator.api.schemas import (
    ExtractIn,
    ExtractOut,
    Facets,
    FieldOut,
    HideReasonOut,
    MentionOut,
)
from vacancy_aggregator.domain.facets import facets as facet_values
from vacancy_aggregator.domain.hide_reasons import REASONS
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.extract.mentions import find_mentions
from vacancy_aggregator.fields import FIELDS

router = APIRouter(tags=["metadata"])

_CACHE: dict[str | None, tuple[float, Facets]] = {}
_CACHE_TTL_S = 60


@router.get("/metadata/fields", response_model=list[FieldOut])
async def fields(specializations: SpecializationStoreDep, places: PlaceStoreDep) -> list[FieldOut]:
    suggestions = {
        "specialization": specializations.load().names,  # spec 013 §4.3
        "place": places.load().names,  # spec 022 §4.2
    }
    return [
        FieldOut(
            name=f.name, type=f.type, label=f.label, values=suggestions.get(f.name, list(f.values))
        )
        for f in FIELDS.values()
    ]


@router.get("/metadata/hide-reasons", response_model=list[HideReasonOut])
async def hide_reasons() -> list[HideReasonOut]:
    """Reasons to hide a position and the fields they watch (spec 029 §3.1), in order."""
    return [
        HideReasonOut(key=r.key, label=r.label, fields=list(r.fields)) for r in REASONS.values()
    ]


@router.get("/metadata/facets", response_model=Facets)
async def facets(session: SessionDep, source_id: str | None = None) -> Facets:
    cached = _CACHE.get(source_id)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL_S:
        return cached[1]
    found = await facet_values(session, source_id)
    result = Facets(values=found.values, extra_keys=found.extra_keys, companies=found.companies)
    _CACHE[source_id] = (time.monotonic(), result)
    return result


@router.post("/extract", response_model=ExtractOut)
async def extract(body: ExtractIn) -> ExtractOut:
    """Nothing is saved: metadata found in the text and where its values are mentioned."""
    return ExtractOut(
        metadata=extract_metadata(body.text),
        mentions=[MentionOut(**vars(m)) for m in find_mentions(body.text)],
    )
