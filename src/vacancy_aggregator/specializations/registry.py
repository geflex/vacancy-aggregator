"""The specializations registry (spec 013 §2, §3): canonical names, synonyms and `fallback`.

Pure. Synonyms follow the skills registry's rules and use its matcher; `fallback` synonyms are
searched only when the ordinary ones found nothing in the title.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from vacancy_aggregator.skills.registry import (
    Registry,
    RegistryError,
    SkillEntry,
    check_unique,
    parse_entry,
)

_NOUN = ("специализация", "специализацией")


@dataclass(frozen=True)
class SpecializationEntry:
    name: str
    synonyms: tuple[str, ...] = ()
    fallback: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "synonyms": list(self.synonyms)}
        if self.fallback:
            out["fallback"] = list(self.fallback)
        return out


@dataclass
class SpecializationRegistry:
    entries: list[SpecializationEntry]
    _main: Registry = field(init=False, repr=False, compare=False)
    _fallback: Registry = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._main = Registry([SkillEntry(e.name, e.synonyms) for e in self.entries])
        self._fallback = Registry(
            [SkillEntry(e.name, e.fallback) for e in self.entries if e.fallback],
            search_names=False,
        )

    @classmethod
    def empty(cls) -> "SpecializationRegistry":
        return cls([])

    @property
    def names(self) -> list[str]:
        return [e.name for e in self.entries]

    @property
    def version(self) -> str:
        data = json.dumps([e.as_dict() for e in self.entries], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def find(self, title: str) -> list[str]:
        """Canonical names found in the title by the first mention; `fallback` — if none."""
        return self._main.find(title) or self._fallback.find(title)

    def canonical(self, value: str) -> str | None:
        """A value as a whole (a name or a synonym) -> the canonical name (spec 047 §4.2)."""
        return self._main.canonical(value)


_ENTRY_KEYS = ("name", "synonyms", "fallback")


def parse_specialization(data: Any, where: str = "") -> SpecializationEntry:
    """One registry item from YAML/JSON; raises RegistryError."""
    prefix = f"{where}: " if where else ""
    if not isinstance(data, dict):
        raise RegistryError([f"{prefix}ожидается объект {{name, synonyms, fallback}}"])
    errors = [f"{prefix}неизвестный ключ {k}" for k in data if k not in _ENTRY_KEYS]
    entry = fallback = None
    try:
        entry = parse_entry({"name": data.get("name"), "synonyms": data.get("synonyms")}, where)
    except RegistryError as exc:
        errors += exc.errors
    try:
        fallback = parse_entry({"name": "-", "synonyms": data.get("fallback")}, where)
    except RegistryError as exc:
        errors += [e.replace("synonyms:", "fallback:") for e in exc.errors]
    if errors or entry is None or fallback is None:
        raise RegistryError(errors)
    return SpecializationEntry(entry.name, entry.synonyms, fallback.synonyms)


def parse_specializations(data: Any) -> SpecializationRegistry:
    """`{specializations: [...]}` (an empty file is an empty registry); raises RegistryError."""
    if data is None:
        return SpecializationRegistry.empty()
    if not isinstance(data, dict) or not isinstance(data.get("specializations", []), list):
        raise RegistryError(["ожидается specializations: [список специализаций]"])
    errors = [f"неизвестный ключ {k}" for k in data if k != "specializations"]
    entries = []
    for i, item in enumerate(data.get("specializations") or []):
        name = item.get("name") if isinstance(item, dict) else None
        try:
            entries.append(
                parse_specialization(item, f"specializations.{i}" + (f" ({name})" if name else ""))
            )
        except RegistryError as exc:
            errors += exc.errors
    errors += check_unique([SkillEntry(e.name, e.synonyms + e.fallback) for e in entries], _NOUN)
    if errors:
        raise RegistryError(errors)
    return SpecializationRegistry(entries)
