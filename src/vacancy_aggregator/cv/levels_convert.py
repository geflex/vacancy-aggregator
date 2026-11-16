"""A variant's chain with levels brought to the format without them, its resumes unchanged
(spec 031 §5.2–§5.3). Pure: documents, registry and today in.

The old resume of a layer at level L is the new resolver over `profile_for_level(doc, L)` with the
chain's `reference` overrides. A converted layer is the old one without the level, plus whatever
the new profile (the senior one) and the converted layers above need to give that same resume.
"""

import copy
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from vacancy_aggregator.cv.levels import (
    DEFAULT_LEVEL,
    layer_for_level,
    level_of,
    profile_for_level,
    reference,
)
from vacancy_aggregator.cv.model import (
    MAIN_WORDING,
    Profile,
    Text,
    clean,
    merge,
)
from vacancy_aggregator.cv.resolve import DEFAULT_FILENAME, Resolution, resolve
from vacancy_aggregator.skills.registry import Registry

type Json = dict[str, Any]


def _text(value: Any) -> Text | None:
    text = Text.model_validate(value) if isinstance(value, dict) else None
    return None if text is None or text.empty else text


def _same(a: Text | None, b: Text | None) -> bool:
    def norm(t: Text | None) -> tuple[str | None, str | None]:
        return (t.get("ru"), t.get("en")) if t else (None, None)

    return norm(a) == norm(b)


@dataclass
class _Shown:
    """What depended on the level, as a merged chain over a profile gives it."""

    title: Text | None
    about: Text | None
    filename: str
    positions: dict[str, tuple[str | None, Text | None]] = field(default_factory=dict)
    texts: dict[tuple[str, str], Text | None] = field(default_factory=dict)


def _shown(profile: Profile, merged: Json) -> _Shown:
    layout = merged.get("layout") or {}
    out = _Shown(
        title=_text(merged.get("title")) or profile.title,
        about=_text(merged.get("about")) or profile.about,
        filename=layout.get("filename") or DEFAULT_FILENAME,
    )
    companies = merged.get("companies") or {}
    for company in profile.companies:
        override = companies.get(company.id) or {}
        own = _text(override.get("position_text"))
        by_id = {p.id: p for p in company.positions}
        chosen = by_id.get(override.get("position") or "")
        chosen = chosen or (company.positions[0] if company.positions else None)
        if own is not None:
            out.positions[company.id] = (None, own)
        else:
            out.positions[company.id] = (chosen.id, chosen.title) if chosen else (None, None)
        achievements = override.get("achievements") or {}
        for achievement in company.achievements:
            a = achievements.get(achievement.id) or {}
            text = _text(a.get("text"))
            if text is None:
                wording = a.get("wording")
                found = next((w for w in achievement.wordings if w.id == wording), None)
                text = found.text if found and wording != MAIN_WORDING else achievement.text
            out.texts[(company.id, achievement.id)] = text
    return out


@dataclass
class _Old:
    """The old resume of a layer: the level's profile and the reference overrides."""

    profile: Profile
    merged: Json


class Converter:
    """Converts chains over one old profile document; profiles per level are built once."""

    def __init__(self, doc: Json, registry: Registry, today: date) -> None:
        self.doc = doc
        self.registry = registry
        self.today = today
        self.new = Profile.model_validate(profile_for_level(doc, DEFAULT_LEVEL))
        self._levels: dict[str, Profile] = {}

    def level_profile(self, level: str) -> Profile:
        if level not in self._levels:
            self._levels[level] = Profile.model_validate(profile_for_level(self.doc, level))
        return self._levels[level]

    def old(self, old_layers: list[Json]) -> _Old:
        merged = merge(*old_layers)
        level = level_of(merged)
        return _Old(self.level_profile(level), reference(merged, self.doc, level))

    def resolve(self, profile: Profile, merged: Json) -> Resolution:
        return resolve(profile, merged, self.registry, self.today)

    def convert(self, old_layers: list[Json], fixed: list[Json] | None = None) -> list[Json]:
        """The layers root first; the first `fixed` ones are already converted (a snapshot's
        base, converted against its own profile)."""
        new_layers = [copy.deepcopy(layer) for layer in fixed or []]
        for i in range(len(new_layers), len(old_layers)):
            old = self.old(old_layers[: i + 1])
            level = level_of(merge(*old_layers[: i + 1]))
            layer = layer_for_level(old_layers[i], self.doc, level)
            new_layers.append(clean(self._patch(layer, new_layers, old)))
        return new_layers

    def _patch(self, layer: Json, above: list[Json], old: _Old) -> Json:
        layer = copy.deepcopy(layer)
        want = _shown(old.profile, old.merged)
        have = _shown(self.new, merge(*above, layer))
        if not _same(want.title, have.title):
            layer["title"] = want.title.model_dump(exclude_none=True) if want.title else {}
        if not _same(want.about, have.about):
            layer["about"] = want.about.model_dump(exclude_none=True) if want.about else {}
        if want.filename != have.filename:
            layer.setdefault("layout", {})["filename"] = want.filename
        companies = {c.id: c for c in self.new.companies}
        for cid, (want_id, want_text) in want.positions.items():
            _, have_text = have.positions.get(cid, (None, None))
            if _same(want_text, have_text):
                continue
            override = layer.setdefault("companies", {}).setdefault(cid, {})
            same_id = next((p for p in companies[cid].positions if p.id == want_id), None)
            if same_id is not None and _same(same_id.title, want_text):
                override.pop("position_text", None)
                override["position"] = same_id.id
            elif want_text is not None:
                override.pop("position", None)
                override["position_text"] = want_text.model_dump(exclude_none=True)
        for (cid, aid), want_text in want.texts.items():
            if _same(want_text, have.texts.get((cid, aid))) or want_text is None:
                continue
            achievement = layer.setdefault("companies", {}).setdefault(cid, {})
            own = achievement.setdefault("achievements", {}).setdefault(aid, {})
            own.pop("wording", None)
            own["text"] = want_text.model_dump(exclude_none=True)
        # Which achievements are shown: by the resolved states of both.
        before = self.resolve(old.profile, old.merged).elements
        after = self.resolve(self.new, merge(*above, layer)).elements
        for ref, state in before.items():
            parts = ref.split(".")
            if len(parts) != 4 or parts[0] != "companies" or parts[2] != "achievements":
                continue
            now = after.get(ref)
            if now is not None and now.included != state.included:
                company = layer.setdefault("companies", {}).setdefault(parts[1], {})
                own = company.setdefault("achievements", {}).setdefault(parts[3], {})
                own["include"] = state.included
        return layer

    def check(self, old_layers: list[Json], new_layers: list[Json]) -> list[str]:
        """Where the converted chain's resume differs from the old one, both languages: the
        resume, its issues and which elements are shown. Empty — the same."""
        out: list[str] = []
        old = self.old(old_layers)
        new = merge(*new_layers)
        for lang in ("ru", "en"):
            a = self.resolve(old.profile, merge(old.merged, {"lang": lang}))
            b = self.resolve(self.new, merge(new, {"lang": lang}))
            for what, x, y in (
                ("резюме", a.cv.model_dump(mode="json"), b.cv.model_dump(mode="json")),
                ("ошибки", _issues(a), _issues(b)),
                ("состав", _included(a), _included(b)),
            ):
                if x != y:
                    out.append(f"{what} ({lang}): {_first_difference(x, y)}")
        return out


def _issues(r: Resolution) -> list[str]:
    return sorted(f"{i.severity} {i.ref} {i.message}" for i in r.issues)


def _included(r: Resolution) -> list[str]:
    return sorted(k for k, s in r.elements.items() if s.included)


def _first_difference(x: Any, y: Any, path: str = "") -> str:
    if isinstance(x, dict) and isinstance(y, dict):
        for k in sorted(set(x) | set(y)):
            if x.get(k) != y.get(k):
                return _first_difference(x.get(k), y.get(k), f"{path}.{k}" if path else k)
    if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
        for i, (a, b) in enumerate(zip(x, y, strict=True)):
            if a != b:
                return _first_difference(a, b, f"{path}[{i}]")
    shown = json.dumps(x, ensure_ascii=False)[:80], json.dumps(y, ensure_ascii=False)[:80]
    return f"{path or '—'}: было {shown[0]}, стало {shown[1]}"
