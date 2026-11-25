"""The source metadata of a vacancy: platform data over extracted values, the place.

Pure functions shared by the upsert (`domain.vacancies`) and the hiding watch (spec 029).
"""

from typing import Any

from vacancy_aggregator.places import PlaceRegistry, current_places, derive_place
from vacancy_aggregator.skills import Registry, current_registry
from vacancy_aggregator.skills.registry import key

__all__ = [
    "PLATFORM_COUNTRY_KEYS",
    "apply_place",
    "build_source_metadata",
    "canonical_manual_skills",
    "keep_filled",
    "platform_skill_names",
]

LLM = "llm"  # confirmed by the hand fill (spec 047 §6.2)


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def build_source_metadata(
    platform: dict[str, Any], extracted: dict[str, Any], registry: Registry | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    """Platform data wins; extracted values only fill empty fields (spec §3.5).

    Skills are the exception (spec 007 §3): the platform's names become canonical, and skills
    found in the text are added after them marked `extracted`.
    """
    registry = registry if registry is not None else current_registry()
    platform = dict(platform)
    if platform.get("skills"):
        platform["skills"] = registry.normalize_skills(platform["skills"])
    found = [{"name": n} for n in extracted.get("skills") or []]
    extracted = {k: v for k, v in extracted.items() if k != "skills"}
    metadata = {k: v for k, v in platform.items() if not _is_empty(v)}
    origin = dict.fromkeys(metadata, "platform")
    for name, value in extracted.items():
        if name not in metadata and not _is_empty(value):
            metadata[name] = value
            origin[name] = "extracted"
    if "skills" in metadata:
        have = {key(s["name"]) for s in metadata["skills"]}
        added = [{**s, "extracted": True} for s in found if key(s["name"]) not in have]
        if added:
            metadata["skills"] = [*metadata["skills"], *added]
    elif found:
        metadata["skills"], origin["skills"] = found, "extracted"
    return metadata, origin


def _skill_names(value: Any) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {key(str(s.get("name", ""))) for s in value if isinstance(s, dict) and s.get("name")}


def keep_filled(
    old_source: dict[str, Any],
    old_origin: dict[str, Any],
    previous: dict[str, Any] | None,
    new_source: dict[str, Any],
    new_origin: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Keep the confirmed `llm` values over a new collection (spec 047 §6.3).

    A field whose old origin is `llm` keeps its value and origin. The value the platform gives
    this time becomes `filled_previous` — what «вернуть исходное» restores. Skills are merged:
    the LLM's additions stay, the platform's skills are added after them, and the details of
    the existing ones come from the new collection.
    """
    source, origin = dict(new_source), dict(new_origin)
    filled = dict(previous or {})
    for field, field_origin in (old_origin or {}).items():
        if field_origin != LLM or field not in (old_source or {}):
            continue
        old_value = old_source[field]
        if field == "skills" and isinstance(old_value, list):
            added = _skill_names(old_value) - _skill_names(
                (filled.get(field) or {}).get("value")
                if isinstance(filled.get(field), dict)
                else None
            )
            merged = [s for s in source.get("skills") or [] if isinstance(s, dict)]
            have = _skill_names(merged)
            for skill in old_value:
                name = str(skill.get("name", "")) if isinstance(skill, dict) else ""
                if name and key(name) in added and key(name) not in have:
                    merged.append(skill)
                    have.add(key(name))
            if merged:
                source["skills"] = merged
                origin["skills"] = LLM if added else origin.get("skills") or "platform"
            else:
                source.pop("skills", None)
                origin.pop("skills", None)
            continue
        platform_value = source.get(field)
        if not _is_empty(platform_value):
            known = filled.get(field)
            if not isinstance(known, dict) or known.get("value") != platform_value:
                filled[field] = {"value": platform_value, "origin": origin.get(field)}
        source[field] = old_value
        origin[field] = LLM
    return source, origin, filled


# Platform keys with a country (a code or a name) of the vacancy (spec 022 §3.1 p.2).
PLATFORM_COUNTRY_KEYS = ("hh.country",)


def apply_place(
    metadata: dict[str, Any],
    origin: dict[str, Any],
    manual: dict[str, Any] | None,
    places: PlaceRegistry | None = None,
) -> None:
    """`place` from the effective location (spec 022 §3.1): the manual one if set, else the
    platform's/extracted; plus the platform's country. In place, into the source metadata."""
    places = places if places is not None else current_places()
    manual = manual or {}
    location = manual["location"] if "location" in manual else metadata.get("location")
    if isinstance(location, str):
        location = [location]
    countries = [
        c
        for value in (metadata.get(k) for k in PLATFORM_COUNTRY_KEYS)
        for c in (value if isinstance(value, list) else [value])
        if isinstance(c, str)
    ]
    derived = derive_place(location or [], countries, places)
    metadata.pop("place", None)
    origin.pop("place", None)
    if derived.place:
        metadata["place"] = derived.place
        origin["place"] = derived.origin or "extracted"


def platform_skill_names(metadata: dict[str, Any]) -> list[str] | None:
    """The platform's own skill names, kept to normalize again later (spec 007 §3.3)."""
    names = [s["name"] for s in metadata.get("skills") or [] if s.get("name")]
    return names or None


def canonical_manual_skills(value: Any, registry: Registry | None = None) -> Any:
    """Manual skills by the registry's names (spec 007 §3.2): only the spelling changes, «not a
    skill» is dropped, repeats are one (the first keeps its details). The score compares names
    in the database without the registry (011 §6.8). Not a list (a cleared value) — as is."""
    if not isinstance(value, list):
        return value
    registry = registry if registry is not None else current_registry()
    return registry.normalize_skills(s for s in value if isinstance(s, dict))
