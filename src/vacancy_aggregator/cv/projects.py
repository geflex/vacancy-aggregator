"""Project visibility in a variant (spec 010 §5). Pure, on plain JSON.

Since 2026-11-19 it is a company's setting (`companies.<id>.show_projects`), not the variant's.
The old top-level `show_projects` is expanded onto the companies by the start step
(`domain.cv.projects`), by the resolver and on import; `drop_show_projects` is the last resort so a
stray one never breaks validation.
"""

from collections.abc import Iterable
from typing import Any


def expand_show_projects(layer: dict[str, Any], company_ids: Iterable[str]) -> dict[str, Any]:
    """A layer's legacy top-level `show_projects` as `companies.<id>.show_projects` for every
    company; a company's own value wins. Without the key — the layer unchanged."""
    if "show_projects" not in layer:
        return layer
    value = layer["show_projects"]
    out = {k: v for k, v in layer.items() if k != "show_projects"}
    if value is not None:
        companies = {cid: dict(own) for cid, own in (out.get("companies") or {}).items()}
        for cid in company_ids:
            companies.setdefault(cid, {}).setdefault("show_projects", value)
        if companies:
            out["companies"] = companies
    return out


def drop_show_projects(doc: dict[str, Any]) -> dict[str, Any]:
    """The layer without a legacy top-level `show_projects` (the resolver and the start step put
    it on companies first)."""
    if "show_projects" not in doc:
        return doc
    return {k: v for k, v in doc.items() if k != "show_projects"}
