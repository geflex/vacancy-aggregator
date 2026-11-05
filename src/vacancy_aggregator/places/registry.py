"""The places registry (spec 022 §2): a tree of countries with their cities, plus regions.

Pure. A node is identified by its canonical name, unique across the registry; a city's parent
is its country. Names and synonyms follow the skills registry's rules and use its matcher.
"""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from vacancy_aggregator.skills.registry import (
    Registry,
    RegistryError,
    SkillEntry,
    check_unique,
    key,
    parse_entry,
)

Kind = Literal["country", "city", "region"]
Origin = Literal["extracted", "platform"]

_NOUN = ("место", "местом")
_CODE_RE = re.compile(r"^[A-Z]{2}$")
# What is left of a location string once its known fragments are cut out: separators only.
_SEPARATORS_RE = re.compile(r"^[\W_]*$")


@dataclass(frozen=True)
class City:
    name: str
    synonyms: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "synonyms": list(self.synonyms)}


@dataclass(frozen=True)
class Country:
    name: str
    code: str | None = None
    synonyms: tuple[str, ...] = ()
    cities: tuple[City, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.code:
            out["code"] = self.code
        out["synonyms"] = list(self.synonyms)
        out["cities"] = [c.as_dict() for c in self.cities]
        return out


@dataclass(frozen=True)
class Region:
    name: str
    synonyms: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "synonyms": list(self.synonyms)}


@dataclass(frozen=True)
class Place:
    """A node of the tree; `country` — the parent of a city."""

    name: str
    kind: Kind
    synonyms: tuple[str, ...] = ()
    country: str | None = None


@dataclass
class PlaceRegistry:
    countries: list[Country]
    regions: list[Region] = field(default_factory=list)
    ignore: tuple[str, ...] = ()
    _nodes: dict[str, Place] = field(init=False, repr=False, compare=False)
    _codes: dict[str, str] = field(init=False, repr=False, compare=False)
    _cities: dict[str, list[str]] = field(init=False, repr=False, compare=False)
    _matcher: Registry = field(init=False, repr=False, compare=False)
    _ignore: Registry = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._nodes, self._codes, self._cities = {}, {}, {}
        for country in self.countries:
            self._nodes[key(country.name)] = Place(country.name, "country", country.synonyms)
            if country.code:
                self._codes[country.code.upper()] = country.name
            self._cities[key(country.name)] = [c.name for c in country.cities]
            for city in country.cities:
                self._nodes[key(city.name)] = Place(city.name, "city", city.synonyms, country.name)
        for region in self.regions:
            self._nodes[key(region.name)] = Place(region.name, "region", region.synonyms)
        self._matcher = Registry([SkillEntry(p.name, p.synonyms) for p in self.places])
        self._ignore = Registry([SkillEntry(text) for text in self.ignore])

    @classmethod
    def empty(cls) -> "PlaceRegistry":
        return cls([])

    @property
    def places(self) -> list[Place]:
        """Every node: countries, each followed by its cities, then regions."""
        return list(self._nodes.values())

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.places]

    @property
    def version(self) -> str:
        """Of the content: editing comments does not re-extract anything."""
        data = json.dumps(
            {
                "countries": [c.as_dict() for c in self.countries],
                "regions": [r.as_dict() for r in self.regions],
                "ignore": list(self.ignore),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def node(self, name: str) -> Place | None:
        return self._nodes.get(key(name))

    def by_code(self, code: str) -> str | None:
        """The country with this ISO 3166-1 alpha-2 code."""
        return self._codes.get(code.strip().upper())

    def canonical(self, value: str) -> str | None:
        """A value as a whole (a name, a synonym or a country code) -> the node's name."""
        found = self._matcher.canonical(value)
        if found is not None:
            return found
        return self.by_code(value) if _CODE_RE.match(value.strip().upper()) else None

    def find(self, text: str) -> list[str]:
        """Names of the nodes mentioned in the text, by the first mention."""
        return self._matcher.find(text)

    def mentions(self, text: str) -> list[tuple[str, int, int]]:
        return self._matcher.mentions(text)

    def country_of(self, name: str) -> str | None:
        """A city's country; a country — itself; a region or an unknown name — None."""
        place = self.node(name)
        if place is None or place.kind == "region":
            return None
        return place.country if place.kind == "city" else place.name

    def reduce(self, names: Iterable[str]) -> list[str]:
        """The most specific nodes (spec 022 §3): no repeats, no country whose city is listed.
        Unknown names stay as they are."""
        out: dict[str, str] = {}
        for name in names:
            place = self.node(name)
            out.setdefault(key(name), place.name if place else name)
        covered = {key(c) for n in out.values() if (c := self._city_country(n))}
        return [n for k, n in out.items() if k not in covered]

    def _city_country(self, name: str) -> str | None:
        place = self.node(name)
        return place.country if place is not None and place.kind == "city" else None

    def expand(self, name: str) -> list[str]:
        """For the filter (spec 022 §4.1): a country and its cities; anything else — itself."""
        place = self.node(name)
        if place is None:
            return [name]
        return [place.name, *self._cities.get(key(place.name), [])]

    def cities(self, country: str) -> list[str]:
        return list(self._cities.get(key(country), []))

    def is_ignored(self, text: str) -> bool:
        """The string is made of `ignore` fragments and separators only."""
        rest = text
        for _, start, end in sorted(self._ignore.mentions(text), key=lambda m: -m[1]):
            rest = rest[:start] + " " + rest[end:]
        return rest != text and bool(_SEPARATORS_RE.match(rest))


@dataclass(frozen=True)
class Derived:
    place: list[str]
    origin: Origin | None
    unmatched: list[str]  # location strings without a single node; unknown platform countries


def derive_place(
    location: Iterable[str], platform_countries: Iterable[str], registry: PlaceRegistry
) -> Derived:
    """`place` of a vacancy (spec 022 §3.1): nodes found in its location strings; a country
    given by the platform is added when neither it nor its cities were found."""
    found: list[str] = []
    unmatched: list[str] = []
    for text in location:
        if not isinstance(text, str) or not text.strip():
            continue
        names = registry.find(text)
        if names:
            found += names
        elif not registry.is_ignored(text):
            unmatched.append(" ".join(text.split()))
    place = registry.reduce(found)
    origin: Origin | None = "extracted" if place else None
    have = {key(c) for n in place if (c := registry.country_of(n))}
    added = False
    for value in platform_countries:
        if not isinstance(value, str) or not value.strip():
            continue
        country = registry.canonical(value)
        if country is None or registry.country_of(country) is None:
            unmatched.append(value.strip())
            continue
        country = registry.country_of(country) or country
        if key(country) not in have:
            place.append(country)
            have.add(key(country))
            added = True
    if added and origin is None:
        origin = "platform"
    return Derived(place, origin, unmatched)


# --- parsing ----------------------------------------------------------------------------------

_COUNTRY_KEYS = ("name", "code", "synonyms", "cities")
_REGION_KEYS = ("name", "synonyms")
_ROOT_KEYS = ("countries", "regions", "ignore")


def _entry(data: Any, keys: tuple[str, ...], where: str) -> tuple[SkillEntry, list[str]]:
    """Name and synonyms by the skills rules; other keys of `keys` are the caller's."""
    if not isinstance(data, dict):
        raise RegistryError([f"{where}: ожидается объект {{{', '.join(keys)}}}"])
    errors = [f"{where}: неизвестный ключ {k}" for k in data if k not in keys]
    try:
        entry = parse_entry({"name": data.get("name"), "synonyms": data.get("synonyms")}, where)
    except RegistryError as exc:
        raise RegistryError(errors + exc.errors) from exc
    return entry, errors


def parse_city(data: Any, where: str = "") -> City:
    """A city: a string or `{name, synonyms}`."""
    if isinstance(data, str):
        data = {"name": data}
    entry, errors = _entry(data, _REGION_KEYS, where or "город")
    if errors:
        raise RegistryError(errors)
    return City(entry.name, entry.synonyms)


def parse_region(data: Any, where: str = "") -> Region:
    entry, errors = _entry(data, _REGION_KEYS, where or "регион")
    if errors:
        raise RegistryError(errors)
    return Region(entry.name, entry.synonyms)


def parse_country(data: Any, where: str = "", *, with_cities: bool = True) -> Country:
    entry, errors = _entry(data, _COUNTRY_KEYS, where or "страна")
    code = data.get("code")
    if code is not None and (not isinstance(code, str) or not _CODE_RE.match(code.strip())):
        errors.append(f"{where or 'страна'}: code — две заглавные латинские буквы (ISO 3166-1)")
        code = None
    cities: list[City] = []
    raw = data.get("cities") or [] if with_cities else []
    if not isinstance(raw, list):
        errors.append(f"{where or 'страна'}: cities — ожидается список")
        raw = []
    for i, item in enumerate(raw):
        name = item.get("name") if isinstance(item, dict) else item
        name = name if isinstance(name, str) else None
        try:
            cities.append(parse_city(item, f"{where}.cities.{i}" + (f" ({name})" if name else "")))
        except RegistryError as exc:
            errors += exc.errors
    if errors:
        raise RegistryError(errors)
    return Country(entry.name, code.strip() if code else None, entry.synonyms, tuple(cities))


def check_places(countries: list[Country], regions: list[Region], ignore: list[str]) -> list[str]:
    """Names and synonyms unique across the registry; codes unique; `ignore` not a name."""
    entries = [SkillEntry(c.name, c.synonyms) for c in countries]
    entries += [SkillEntry(city.name, city.synonyms) for c in countries for city in c.cities]
    entries += [SkillEntry(r.name, r.synonyms) for r in regions]
    errors = check_unique(entries, _NOUN)
    codes: dict[str, str] = {}
    for c in countries:
        if c.code and c.code in codes:
            errors.append(f"код {c.code} уже занят страной «{codes[c.code]}»")
        elif c.code:
            codes[c.code] = c.name
    names = {key(s) for e in entries for s in (e.name, *e.synonyms)}
    errors += [f"ignore: «{t}» — это имя места" for t in ignore if key(t) in names]
    return errors


def parse_places(data: Any) -> PlaceRegistry:
    """`{countries: [...], regions: [...], ignore: [...]}` (an empty file is an empty registry);
    raises RegistryError."""
    if data is None:
        return PlaceRegistry.empty()
    if not isinstance(data, dict):
        raise RegistryError(["ожидается countries: [список стран]"])
    errors = [f"неизвестный ключ {k}" for k in data if k not in _ROOT_KEYS]
    countries: list[Country] = []
    regions: list[Region] = []
    lists = {}
    for root in ("countries", "regions"):
        lists[root] = data.get(root) or []
        if not isinstance(lists[root], list):
            errors.append(f"{root}: ожидается список")
            lists[root] = []
    for i, item in enumerate(lists["countries"]):
        name = item.get("name") if isinstance(item, dict) else None
        try:
            countries.append(parse_country(item, f"countries.{i}" + (f" ({name})" if name else "")))
        except RegistryError as exc:
            errors += exc.errors
    for i, item in enumerate(lists["regions"]):
        name = item.get("name") if isinstance(item, dict) else None
        try:
            regions.append(parse_region(item, f"regions.{i}" + (f" ({name})" if name else "")))
        except RegistryError as exc:
            errors += exc.errors
    ignore = data.get("ignore") or []
    if not isinstance(ignore, list) or not all(isinstance(t, str) and t.strip() for t in ignore):
        errors.append("ignore: ожидается список непустых строк")
        ignore = []
    ignore = [" ".join(t.split()) for t in ignore]
    errors += check_places(countries, regions, ignore)
    if errors:
        raise RegistryError(errors)
    return PlaceRegistry(countries, regions, tuple(ignore))
