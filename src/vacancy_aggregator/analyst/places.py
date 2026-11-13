"""The places registry as `analyst.places` (spec 025 §3.2).

The tree lives in `config/places.yaml`, not in the database; a query that reads the view gets the
registry's nodes as a transaction setting (migration 0028), as the match views get the scores.
"""

import json

from vacancy_aggregator.places.registry import PlaceRegistry

SETTING = "va.places"


def places_settings(registry: PlaceRegistry, views: frozenset[str]) -> dict[str, str]:
    """`{va.places: [[place, kind, country], …]}` if the query reads `places`; else none."""
    if "places" not in views:
        return {}
    rows = [[p.name, p.kind, registry.country_of(p.name)] for p in registry.places]
    return {SETTING: json.dumps(rows, ensure_ascii=False)}
