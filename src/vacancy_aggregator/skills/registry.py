"""The skills registry: canonical names, synonyms and categories (spec 007 §2, §3).

Pure: the parsed `skills.yaml` in, a compiled matcher out. A synonym is a plain string (case-
insensitive, a separate "word" in text) or `/regex/` (case-sensitive unless `(?i)`).
"""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Final

# `canonical()` of a name that is listed as "not a skill".
NOT_SKILL: Final = "\0not-skill"

# Not a letter and not a digit on either side: finds `C#`, `C++`, `.NET`, `CI/CD`.
_BEFORE = r"(?<![^\W_])"
_AFTER = r"(?![^\W_])"


class RegistryError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass(frozen=True)
class Category:
    """A flat group of skills (spec 007 §2.1); `en` — the English name for resumes."""

    name: str
    en: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.en:
            out["en"] = self.en
        return out


@dataclass(frozen=True)
class SkillEntry:
    name: str
    synonyms: tuple[str, ...] = ()
    not_skill: bool = False
    categories: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "synonyms": list(self.synonyms)}
        if self.not_skill:
            out["not_skill"] = True
        if self.categories:
            out["categories"] = list(self.categories)
        return out

    def matching_dict(self) -> dict[str, Any]:
        """What matching depends on: categories do not re-extract vacancies."""
        out = self.as_dict()
        out.pop("categories", None)
        return out


def key(text: str) -> str:
    """The comparable form of a name: case and repeated spaces ignored."""
    return " ".join(text.split()).casefold()


def is_regex(synonym: str) -> bool:
    return len(synonym) > 2 and synonym.startswith("/") and synonym.endswith("/")


def _compile(synonym: str) -> re.Pattern[str]:
    return re.compile(synonym[1:-1])


def _plain_pattern(synonym: str) -> str:
    return r"\s+".join(re.escape(part) for part in synonym.split())


@dataclass
class Registry:
    entries: list[SkillEntry]
    categories: list[Category] = field(default_factory=list)
    # False: names are not searched in text, only synonyms (spec 012 `fallback`).
    search_names: bool = True
    _plain: dict[str, SkillEntry] = field(init=False, repr=False, compare=False)
    _regexes: list[tuple[re.Pattern[str], SkillEntry]] = field(
        init=False, repr=False, compare=False
    )
    _text_re: re.Pattern[str] | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._plain = {}
        self._regexes = []
        searched: set[str] = set()
        for entry in self.entries:
            # With regex synonyms the name itself is not searched in text (`Go` vs "go to").
            name_searched = self.search_names and not any(is_regex(s) for s in entry.synonyms)
            for synonym in (entry.name, *entry.synonyms):
                if is_regex(synonym):
                    self._regexes.append((_compile(synonym), entry))
                    continue
                self._plain.setdefault(key(synonym), entry)
                if not entry.not_skill and (synonym is not entry.name or name_searched):
                    searched.add(key(synonym))
        self._text_re = (
            re.compile(
                _BEFORE
                + "(?:"
                + "|".join(map(_plain_pattern, sorted(searched, key=len, reverse=True)))
                + ")"
                + _AFTER,
                re.I,
            )
            if searched
            else None
        )

    @classmethod
    def empty(cls) -> "Registry":
        return cls([])

    @property
    def version(self) -> str:
        """Of the content, not the file: editing comments does not re-extract anything."""
        data = json.dumps(
            [e.matching_dict() for e in self.entries], ensure_ascii=False, sort_keys=True
        )
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def find(self, text: str) -> list[str]:
        """Canonical names of the skills mentioned in the text, by the first mention."""
        hits: dict[str, int] = {}

        def hit(entry: SkillEntry, at: int) -> None:
            if not entry.not_skill and at < hits.get(entry.name, len(text) + 1):
                hits[entry.name] = at

        if self._text_re is not None:
            for m in self._text_re.finditer(text):
                hit(self._plain[key(m.group())], m.start())
        for rx, entry in self._regexes:
            if m := rx.search(text):
                hit(entry, m.start())
        return sorted(hits, key=hits.__getitem__)

    def mentions(self, text: str) -> list[tuple[str, int, int]]:
        """Every mention as `(canonical name, start, end)`, in text order (spec 008 §4)."""
        found: list[tuple[str, int, int]] = []
        if self._text_re is not None:
            for m in self._text_re.finditer(text):
                entry = self._plain[key(m.group())]
                if not entry.not_skill:
                    found.append((entry.name, m.start(), m.end()))
        for rx, entry in self._regexes:
            if not entry.not_skill:
                found += [
                    (entry.name, m.start(), m.end())
                    for m in rx.finditer(text)
                    if m.end() > m.start()
                ]
        return sorted(found, key=lambda m: (m[1], -m[2]))

    def entry(self, name: str) -> SkillEntry | None:
        """The entry by its canonical name (case-insensitive)."""
        k = key(name)
        return next((e for e in self.entries if key(e.name) == k), None)

    def canonical(self, name: str) -> str | None:
        """A platform's skill name as a whole: the canonical name, `NOT_SKILL` or None."""
        entry = self._plain.get(key(name))
        if entry is None:
            stripped = " ".join(name.split())
            entry = next((e for rx, e in self._regexes if rx.fullmatch(stripped)), None)
        if entry is None:
            return None
        return NOT_SKILL if entry.not_skill else entry.name

    def normalize(self, names: Iterable[str]) -> list[str]:
        """Canonical names; unknown ones as is (the first spelling); no repeats, no non-skills."""
        return [s["name"] for s in self.normalize_skills({"name": n} for n in names)]

    def normalize_skills(self, skills: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """`normalize` over skill objects; a repeat keeps the first one's details (007 §3.2)."""
        out: dict[str, dict[str, Any]] = {}
        for skill in skills:
            name = " ".join(str(skill.get("name", "")).split())
            if not name:
                continue
            canonical = self.canonical(name)
            if canonical == NOT_SKILL:
                continue
            value = canonical or name
            out.setdefault(key(value), {**skill, "name": value})
        return list(out.values())


_ENTRY_KEYS = ("name", "synonyms", "not_skill", "categories")


def parse_entry(data: Any, where: str = "") -> SkillEntry:
    """One registry item from YAML/JSON; raises RegistryError."""
    prefix = f"{where}: " if where else ""
    if not isinstance(data, dict):
        raise RegistryError([f"{prefix}ожидается объект {{name, synonyms, not_skill}}"])
    errors = [f"{prefix}неизвестный ключ {k}" for k in data if k not in _ENTRY_KEYS]
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{prefix}пустое название")
        name = ""
    synonyms = data.get("synonyms") or []
    if not isinstance(synonyms, list) or not all(isinstance(s, str) for s in synonyms):
        errors.append(f"{prefix}synonyms: ожидается список строк")
        synonyms = []
    not_skill = data.get("not_skill", False)
    if not isinstance(not_skill, bool):
        errors.append(f"{prefix}not_skill: ожидается true/false")
    categories = data.get("categories") or []
    if not isinstance(categories, list) or not all(isinstance(c, str) for c in categories):
        errors.append(f"{prefix}categories: ожидается список строк")
        categories = []
    for synonym in synonyms:
        if not synonym.strip():
            errors.append(f"{prefix}пустой синоним")
        elif is_regex(synonym):
            try:
                _compile(synonym)
            except re.error as exc:
                errors.append(f"{prefix}невалидная регулярка {synonym}: {exc}")
    if errors:
        raise RegistryError(errors)
    cleaned = [s if is_regex(s) else " ".join(s.split()) for s in synonyms]
    own = dict.fromkeys(" ".join(c.split()) for c in categories if c.strip())
    return SkillEntry(" ".join(name.split()), tuple(cleaned), not_skill is True, tuple(own))


def parse_category(data: Any, where: str = "") -> Category:
    prefix = f"{where}: " if where else ""
    if not isinstance(data, dict):
        raise RegistryError([f"{prefix}ожидается объект {{name, en}}"])
    errors = [f"{prefix}неизвестный ключ {k}" for k in data if k not in ("name", "en")]
    name, en = data.get("name"), data.get("en")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{prefix}пустое название категории")
    if en is not None and not isinstance(en, str):
        errors.append(f"{prefix}en: ожидается строка")
    if errors:
        raise RegistryError(errors)
    return Category(" ".join(str(name).split()), " ".join(en.split()) if en else None)


def check_categories(categories: list[Category], entries: list[SkillEntry]) -> list[str]:
    """Category names are unique; skills refer to existing categories only."""
    errors, known = [], set()
    for category in categories:
        if key(category.name) in known:
            errors.append(f"категория «{category.name}» уже есть")
        known.add(key(category.name))
    for entry in entries:
        errors += [
            f"навык «{entry.name}»: неизвестная категория «{c}»"
            for c in entry.categories
            if key(c) not in known
        ]
    return errors


def check_unique(
    entries: list[SkillEntry], noun: tuple[str, str] = ("навык", "навыком")
) -> list[str]:
    """One spelling — one skill: names and plain synonyms are unique, case-insensitive.
    `noun` — the item in error messages: (nominative, instrumental)."""
    errors = []
    owner: dict[str, str] = {}
    for entry in entries:
        own: set[str] = set()
        for synonym in (entry.name, *entry.synonyms):
            if is_regex(synonym):
                continue
            k = key(synonym)
            if k in own:
                continue
            own.add(k)
            if k in owner:
                if synonym == entry.name and key(owner[k]) == k:
                    errors.append(f"{noun[0]} «{entry.name}» уже есть")
                else:
                    errors.append(f"«{synonym}» уже занят {noun[1]} «{owner[k]}»")
            else:
                owner[k] = entry.name
    return errors


def parse_registry(data: Any) -> Registry:
    """`{skills: [...]}` (an empty file is an empty registry); raises RegistryError."""
    if data is None:
        return Registry.empty()
    if not isinstance(data, dict) or not isinstance(data.get("skills", []), list):
        raise RegistryError(["ожидается skills: [список навыков]"])
    if not isinstance(data.get("categories", []), list):
        raise RegistryError(["ожидается categories: [список категорий]"])
    entries, categories, errors = [], [], []
    for i, item in enumerate(data.get("categories") or []):
        try:
            categories.append(parse_category(item, f"categories.{i}"))
        except RegistryError as exc:
            errors += exc.errors
    for i, item in enumerate(data.get("skills") or []):
        name = item.get("name") if isinstance(item, dict) else None
        try:
            entries.append(parse_entry(item, f"skills.{i}" + (f" ({name})" if name else "")))
        except RegistryError as exc:
            errors += exc.errors
    errors += check_unique(entries)
    errors += check_categories(categories, entries)
    if errors:
        raise RegistryError(errors)
    return Registry(entries, categories)
