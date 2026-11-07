"""`places.yaml`: loading by mtime and edits from the UI (spec 022 §2, §4.3).

Edits go into the round-trip document, so comments survive; a file with errors refuses edits and
keeps the last valid registry in use (as the skills registry).
"""

from dataclasses import replace
from functools import lru_cache
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.places.registry import (
    City,
    Country,
    Kind,
    PlaceRegistry,
    Region,
    parse_places,
)
from vacancy_aggregator.skills.registry import key
from vacancy_aggregator.skills.store import RegistryStore


class PlaceNotFound(KeyError):
    pass


def _flow(items: tuple[str, ...] | list[str]) -> CommentedSeq:
    seq = CommentedSeq(items)
    seq.fa.set_flow_style()
    return seq


def city_node(city: City) -> Any:
    """A city without synonyms is a plain string; with them — a flow map."""
    if not city.synonyms:
        return city.name
    node = CommentedMap(name=city.name, synonyms=_flow(city.synonyms))
    node.fa.set_flow_style()
    return node


def country_node(country: Country) -> CommentedMap:
    node = CommentedMap(name=country.name)
    if country.code:
        node["code"] = country.code
    node["synonyms"] = _flow(country.synonyms)
    node["cities"] = CommentedSeq(city_node(c) for c in country.cities)
    return node


def region_node(region: Region) -> CommentedMap:
    return CommentedMap(name=region.name, synonyms=_flow(region.synonyms))


def _name_of(item: Any) -> str:
    if isinstance(item, str):
        return item
    return str(item.get("name", "")) if isinstance(item, dict) else ""


def _seq(doc: CommentedMap, root: str) -> CommentedSeq:
    seq = doc.get(root)
    if not isinstance(seq, CommentedSeq):
        seq = doc[root] = CommentedSeq()
    return seq


Found = tuple[Kind, CommentedSeq, int, dict[Any, Any] | None]  # kind, list, index, city's country


def _locate(doc: CommentedMap, name: str) -> Found:
    k = key(name)
    for country in _seq(doc, "countries"):
        if not isinstance(country, dict):
            continue
        if key(_name_of(country)) == k:
            countries = _seq(doc, "countries")
            return "country", countries, countries.index(country), None
        cities = country.get("cities")
        if isinstance(cities, CommentedSeq):
            for i, city in enumerate(cities):
                if key(_name_of(city)) == k:
                    return "city", cities, i, country
    regions = _seq(doc, "regions")
    for i, region in enumerate(regions):
        if key(_name_of(region)) == k:
            return "region", regions, i, None
    raise PlaceNotFound(name)


def _renamed(synonyms: tuple[str, ...], old: str, new: str) -> tuple[str, ...]:
    """A renamed node keeps its old name as a synonym (spec 022 §2.2)."""
    if key(old) == key(new) or any(key(s) == key(old) for s in synonyms):
        return synonyms
    return (*synonyms, old)


class PlaceStore(RegistryStore[PlaceRegistry, Any]):
    ROOT = "countries"
    NOT_FOUND = PlaceNotFound

    def _empty(self) -> PlaceRegistry:
        return PlaceRegistry.empty()

    def _parse_data(self, data: Any) -> PlaceRegistry:
        return parse_places(data)

    def _node(self, entry: Any) -> CommentedMap:
        return country_node(entry)

    def add(self, entry: Country | Region | City, country: str | None = None) -> PlaceRegistry:
        """A country or a region at the root; a city into `country`."""

        def change(doc: CommentedMap) -> None:
            if isinstance(entry, Country):
                _seq(doc, "countries").append(country_node(entry))
            elif isinstance(entry, Region):
                _seq(doc, "regions").append(region_node(entry))
            else:
                kind, seq, i, _ = _locate(doc, country or "")
                if kind != "country":
                    raise PlaceNotFound(country or "")
                parent = seq[i]
                if not isinstance(parent.get("cities"), CommentedSeq):
                    parent["cities"] = CommentedSeq()
                parent["cities"].append(city_node(entry))

        return self._edit(change, whole=True)

    def update_node(
        self, name: str, entry: Country | Region | City, country: str | None = None
    ) -> PlaceRegistry:
        """Name and synonyms (a country's code); a country keeps its cities; a city may move to
        another `country`. The old name of a renamed node becomes its synonym."""

        def change(doc: CommentedMap) -> None:
            kind, seq, i, parent = _locate(doc, name)
            old = _name_of(seq[i])
            if kind == "country" and isinstance(entry, Country):
                node = seq[i]
                node["name"] = entry.name
                if entry.code:
                    node["code"] = entry.code
                else:
                    node.pop("code", None)
                node["synonyms"] = _flow(_renamed(entry.synonyms, old, entry.name))
            elif kind == "region" and isinstance(entry, Region):
                seq[i]["name"] = entry.name
                seq[i]["synonyms"] = _flow(_renamed(entry.synonyms, old, entry.name))
            elif kind == "city" and isinstance(entry, City):
                city = replace(entry, synonyms=_renamed(entry.synonyms, old, entry.name))
                target = parent
                if country is not None and key(country) != key(_name_of(parent)):
                    t_kind, t_seq, t_i, _ = _locate(doc, country)
                    if t_kind != "country":
                        raise PlaceNotFound(country)
                    target = t_seq[t_i]
                if target is parent:
                    seq[i] = city_node(city)
                else:
                    seq.pop(i)
                    assert target is not None
                    if not isinstance(target.get("cities"), CommentedSeq):
                        target["cities"] = CommentedSeq()
                    target["cities"].append(city_node(city))
            else:
                raise PlaceNotFound(name)

        return self._edit(change, whole=True)

    def delete_node(self, name: str) -> PlaceRegistry:
        def change(doc: CommentedMap) -> None:
            _, seq, i, _ = _locate(doc, name)
            seq.pop(i)

        return self._edit(change, whole=True)

    def add_synonym(self, name: str, synonym: str) -> PlaceRegistry:
        """«Добавить синонимом к …» (spec 022 §4.3)."""
        synonym = " ".join(synonym.split())

        def change(doc: CommentedMap) -> None:
            kind, seq, i, _ = _locate(doc, name)
            item = seq[i]
            if kind == "city" and isinstance(item, str):
                seq[i] = city_node(City(item, (synonym,)))
                return
            synonyms = list(item.get("synonyms") or [])
            if all(key(s) != key(synonym) for s in synonyms):
                item["synonyms"] = _flow([*synonyms, synonym])

        return self._edit(change, whole=True)

    def set_ignore(self, texts: list[str]) -> PlaceRegistry:
        def change(doc: CommentedMap) -> None:
            doc["ignore"] = _flow([" ".join(t.split()) for t in texts if t.strip()])

        return self._edit(change, whole=True)

    def add_ignore(self, text: str) -> PlaceRegistry:
        current = list(self.registry.ignore)
        if any(key(t) == key(text) for t in current):
            return self.registry
        return self.set_ignore([*current, text])


@lru_cache
def get_place_store() -> PlaceStore:
    return PlaceStore(get_env().places_path)


def current_places() -> PlaceRegistry:
    return get_place_store().registry
