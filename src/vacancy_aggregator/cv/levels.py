"""Documents with resume levels (before spec 031), seen as one level saw them. Pure, on plain JSON.

Before 031 a variant had a level (`junior`…`lead`): the title, «О себе», the job title at each
company, the choice of achievements and `{grade}` depended on it. `profile_for_level(doc, L)` is
the profile in the new format that the new resolver reads the way the old one read it at level L;
`reference(merged, L, …)` — the chain's merged overrides in the new format, as level L saw them.
Together they reproduce the old resume without the old code (spec 031 §5).
"""

import copy
import json
import re
from typing import Any

LEVELS = ("junior", "middle", "senior", "lead")
DEFAULT_LEVEL = "senior"  # a variant with no level in its chain
GRADES = {"junior": "Junior", "middle": "Middle", "senior": "Senior", "lead": "Lead"}
OLD_DEFAULT_FILENAME = "{name}_{grade}_Python"

# The profile's level catalog when a level was not stored (the model's old defaults).
_DEFAULT_NAMES = {
    "junior": ("Junior-разработчик", "Junior Software Engineer"),
    "middle": ("Разработчик", "Software Engineer"),
    "senior": ("Senior-разработчик", "Senior Software Engineer"),
    "lead": ("Ведущий разработчик", "Lead Software Engineer"),
}

_GRADE = re.compile(r"\{\{|\}\}|\{grade\}")

type Json = dict[str, Any]


def profile_has_levels(doc: Json) -> bool:
    if "levels" in doc or "about_by_level" in doc:
        return True
    for company in doc.get("companies") or []:
        if any("level" in p for p in company.get("positions") or []):
            return True
        if any("levels" in a for a in company.get("achievements") or []):
            return True
    return False


def overrides_have_level(doc: Json) -> bool:
    return "level" in doc


def overrides_without_level(doc: Json) -> Json:
    """Overrides read without the start step (spec 031 §5.3): the level is dropped, a chosen
    position level stays — it is the position's id after the step."""
    if "level" not in doc:
        return doc
    return {k: v for k, v in doc.items() if k != "level"}


def level_of(merged: Json) -> str:
    level = merged.get("level")
    return level if level in LEVELS else DEFAULT_LEVEL


def catalog(doc: Json) -> dict[str, Json]:
    """The profile's levels with the old defaults: `{level: {position, title, grade}}`."""
    stored = doc.get("levels") or {}
    out = {}
    for level in LEVELS:
        ru, en = _DEFAULT_NAMES[level]
        default = {"position": {"ru": ru, "en": en}, "title": {"ru": ru, "en": en}, "grade": None}
        out[level] = {**default, **(stored.get(level) or {})}
    return out


def _value(text: Json | None, lang: str) -> str | None:
    value = (text or {}).get(lang)
    return value if isinstance(value, str) and value.strip() else None


def grade(levels: dict[str, Json], level: str, lang: str) -> str:
    return _value(levels[level].get("grade"), lang) or GRADES[level]


def _is_text(value: Any) -> bool:
    return isinstance(value, dict) and bool(value) and set(value) <= {"ru", "en"}


def _fill(value: str, grade_text: str) -> str:
    return _GRADE.sub(lambda m: grade_text if m.group() == "{grade}" else m.group(), value)


def _with_grade(text: Json, levels: dict[str, Json], level: str) -> Json:
    out = dict(text)
    for lang in ("ru", "en"):
        value = out.get(lang)
        if isinstance(value, str) and "{grade}" in value:
            out[lang] = _fill(value, grade(levels, level, lang))
    return out


def _grades_filled(value: Any, levels: dict[str, Json], level: str) -> Any:
    """Every bilingual text with `{grade}` filled in for the level (`{{`/`}}` stay)."""
    if _is_text(value):
        return _with_grade(value, levels, level)
    if isinstance(value, dict):
        return {k: _grades_filled(v, levels, level) for k, v in value.items()}
    if isinstance(value, list):
        return [_grades_filled(v, levels, level) for v in value]
    return value


def _norm(text: Json | None) -> str:
    return json.dumps([_value(text, "ru"), _value(text, "en")], ensure_ascii=False)


def position_ids(company: Json, levels: dict[str, Json]) -> tuple[list[Json], dict[str, str]]:
    """The company's positions in the new format, highest level first, and `{level: id}`. A
    position's id is its level; positions with the same text are one, under the highest level."""
    stored = sorted(
        (p for p in company.get("positions") or [] if p.get("level") in LEVELS),
        key=lambda p: LEVELS.index(p["level"]),
        reverse=True,
    )
    positions: list[Json] = []
    ids: dict[str, str] = {}
    seen: dict[str, str] = {}
    for p in stored:
        # A stored title is used even if empty (an error then), as the old resolver did.
        title = p.get("title")
        text = title if title is not None else levels[p["level"]]["position"]
        key = _norm(text)
        if key in seen:
            ids[p["level"]] = seen[key]
            continue
        seen[key] = ids[p["level"]] = p["level"]
        positions.append({"id": p["level"], "title": copy.deepcopy(text)})
    return positions, ids


def _default_position(company: Json, level: str, ids: dict[str, str]) -> str | None:
    """The position a level got: the highest one not above it."""
    top = LEVELS.index(level)
    fitting = [
        p["level"]
        for p in company.get("positions") or []
        if p.get("level") in LEVELS and LEVELS.index(p["level"]) <= top
    ]
    return ids[max(fitting, key=LEVELS.index)] if fitting else None


def profile_for_level(doc: Json, level: str) -> Json:
    """The profile as a resume of the level saw it, in the new format (spec 031 §5.1)."""
    if not profile_has_levels(doc):
        return doc
    doc = copy.deepcopy(doc)
    levels = catalog(doc)
    about_by_level = doc.pop("about_by_level", None) or {}
    doc.pop("levels", None)
    doc["title"] = levels[level]["title"]
    # As the old resolver: the level's text if stored, else the common one.
    if about_by_level.get(level) is not None:
        doc["about"] = about_by_level[level]
    for company in doc.get("companies") or []:
        positions, ids = position_ids(company, levels)
        first = _default_position(company, level, ids)
        company["positions"] = sorted(positions, key=lambda p: p["id"] != first)
        for achievement in company.get("achievements") or []:
            tags = achievement.pop("levels", None) or []
            if tags and level not in tags:
                achievement["off_by_default"] = True
    return _grades_filled(doc, levels, level)


def _own_position(
    override: Json, company: Json | None, levels: dict[str, Json], level: str
) -> None:
    """A chosen position level → the position's id, or its text if the company has no such
    position (the old resolver took the catalog's then)."""
    chosen = override.get("position")
    if company is None or chosen not in LEVELS:
        return
    _, ids = position_ids(company, levels)
    if chosen in ids:
        override["position"] = ids[chosen]
    else:
        del override["position"]
        override["position_text"] = _with_grade(levels[chosen]["position"], levels, level)


def layer_for_level(layer: Json, doc: Json, level: str) -> Json:
    """A variant's own overrides without the level: positions by id, `{grade}` filled in."""
    levels = catalog(doc)
    companies = {c["id"]: c for c in doc.get("companies") or []}
    out = copy.deepcopy(layer)
    out.pop("level", None)
    for cid, override in (out.get("companies") or {}).items():
        if isinstance(override, dict):
            _own_position(override, companies.get(cid), levels, level)
    return _grades_filled(out, levels, level)


def reference(merged: Json, doc: Json, level: str) -> Json:
    """The chain's merged overrides as the level saw them (spec 031 §5.2): over
    `profile_for_level(doc, level)` the new resolver gives the old resume. The file name is set:
    the old default had `{grade}`."""
    out = layer_for_level(merged, doc, level)
    layout = dict(out.get("layout") or {})
    template = layout.get("filename") or OLD_DEFAULT_FILENAME
    layout["filename"] = template.replace("{grade}", grade(catalog(doc), level, "en"))
    out["layout"] = layout
    return out
