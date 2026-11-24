"""The geography of remote work (spec 043).

Some platforms state where one may work remotely — not the vacancy's country. The field is
derived from the platform's stored data (extras and `raw`), so stored vacancies get it without
fetching their pages again (spec 043 §3.3). hh gives no such data: its country is the vacancy's,
not the remote one.
"""

import re
from collections.abc import Mapping
from typing import Any

from vacancy_aggregator.places import PlaceRegistry, current_places
from vacancy_aggregator.skills.registry import key

__all__ = ["apply_remote_country", "canonical", "remote_values"]

# `Global` is not a registry synonym: the word is common in texts and would give false places in
# the extractor (spec 022 §3.2). Here it is unambiguous.
_GLOBAL = {"global", "globally"}
_WORLD_WIDE = {"worldwide", "world wide", "global", "globally", "anywhere", "весь мир"}
_HIREHI_REMOTE = re.compile(r"удал[её]нн?о\s+по\s+(?P<where>.+)", re.I)
_HIRIFY_REMOTE = re.compile(r"remote\s*\((?P<scope>[^)]*)\)", re.I)
_ANYWHERE_IN_THE_WORLD = re.compile(r"anywhere\s+in\s+the\s+world", re.I)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def _raw_text(raw: Mapping[str, Any] | None, *keys: str) -> str:
    value: Any = raw
    for name in keys:
        if not isinstance(value, Mapping):
            return ""
        value = value.get(name)
    return _text(value)


def _is_remote(metadata: Mapping[str, Any]) -> bool:
    return "remote" in _list(metadata.get("work_format"))


def _is_world_wide(text: str) -> bool:
    """`Global`, `Worldwide`, `Anywhere` alone; `Anywhere in Latin America` is a region."""
    plain = " ".join(text.split()).casefold()
    return plain in _WORLD_WIDE or bool(_ANYWHERE_IN_THE_WORLD.fullmatch(plain))


def _places_in(location: Any, places: PlaceRegistry) -> list[str]:
    """Places mentioned in the location strings: a city as its country, a country/region as is."""
    values: list[str] = []
    for text in _list(location):
        found = places.find(text)
        if found:
            for name in found:
                values.append(places.country_of(name) or name)
        elif _is_world_wide(text):
            values.append("Весь мир")
    return values


def _hirehi(raw: Mapping[str, Any] | None) -> list[str]:
    """`Формат: удалённо по РФ` -> `РФ`; plain `удалённо` says nothing about the geography."""
    match = _HIREHI_REMOTE.search(_raw_text(raw, "props", "формат"))
    return [match.group("where").strip()] if match else []


def _hirify(metadata: Mapping[str, Any], raw: Mapping[str, Any] | None) -> list[str]:
    """`remote (Global)`, `remote (только CIS)/hybrid`, `remote (только Brazil/Colombia)`."""
    text = _text(metadata.get("hirify.work_format")) or _raw_text(raw, "fields", "Формат работы")
    values: list[str] = []
    for match in _HIRIFY_REMOTE.finditer(text):
        for part in match.group("scope").split("/"):
            part = re.sub(r"^только\s+", "", part.strip(), flags=re.I)
            if part:
                values.append("Весь мир" if key(part) in _GLOBAL else part)
    return values


def _rvc(
    metadata: Mapping[str, Any], raw: Mapping[str, Any] | None, places: PlaceRegistry
) -> list[str]:
    """`Worldwide Remote`; `Remote In-Country` takes its geography from the vacancy's location."""
    arrangement = _text(metadata.get("rvc.work_arrangement")) or _raw_text(raw, "arrangement")
    plain = arrangement.casefold()
    if "worldwide" in plain:
        return ["Весь мир"]
    if "in-country" in plain or "in_country" in plain:
        return _places_in(metadata.get("location"), places)
    return []


def _talanto(metadata: Mapping[str, Any], places: PlaceRegistry) -> list[str]:
    """A remote talanto vacancy's `где` is where one may work: countries, regions, cities."""
    return _places_in(metadata.get("location"), places) if _is_remote(metadata) else []


def _getmatch(metadata: Mapping[str, Any]) -> list[str]:
    """Only the explicit world-wide scope; its pins are the vacancy's location."""
    if not _is_remote(metadata):
        return []
    return ["Весь мир" for text in _list(metadata.get("location")) if _is_world_wide(text)]


def remote_values(
    metadata: Mapping[str, Any], raw: Mapping[str, Any] | None, places: PlaceRegistry
) -> list[str]:
    """The platform's own geography values, before canonicalization (spec 043 §3.1)."""
    if "hirehi.country" in metadata or _raw_text(raw, "props", "формат"):
        return _hirehi(raw)
    if any(name.startswith("hirify.") for name in metadata):
        return _hirify(metadata, raw)
    if "rvc.work_arrangement" in metadata or _raw_text(raw, "arrangement"):
        return _rvc(metadata, raw, places)
    if "talanto.meta" in metadata:
        return _talanto(metadata, places)
    if any(name.startswith("getmatch.") for name in metadata):
        return _getmatch(metadata)
    return []


def canonical(values: list[str], places: PlaceRegistry) -> list[str]:
    """Registry names of countries/regions; unknown values stay as written (spec 043 §3.2)."""
    out: dict[str, str] = {}
    for value in values:
        text = " ".join(value.split())
        if not text:
            continue
        if key(text) in _GLOBAL:
            text = "Весь мир"
        node = places.canonical(text)
        name = (places.country_of(node) or node) if node is not None else text
        out.setdefault(key(name), name)
    return list(out.values())


def apply_remote_country(
    metadata: dict[str, Any],
    origin: dict[str, Any],
    raw: Mapping[str, Any] | None,
    places: PlaceRegistry | None = None,
) -> None:
    """Re-derive `remote_country` from the platform's stored data into the source metadata."""
    places = places if places is not None else current_places()
    metadata.pop("remote_country", None)
    origin.pop("remote_country", None)
    values = canonical(remote_values(metadata, raw, places), places)
    if values:
        metadata["remote_country"] = values
        origin["remote_country"] = "platform"
