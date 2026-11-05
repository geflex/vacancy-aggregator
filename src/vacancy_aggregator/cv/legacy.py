"""Documents written before spec 018, brought to its format (spec 018 §4.1). Pure, on plain JSON.

- profile `hidden_skills` → `skill_options.<skill>.hide_in_skills`;
- profile `skill_order` + the registry's categories → `skill_categories`;
- overrides `excluded_skills` → `exclude`, `hidden_skills` → `hide_in_skills`;
- overrides `extra_skills` (skills without experience, gone with 018 §3.7) → `core_skills` shown
  in «Навыки» (`hide_in_skills: false`).
"""

from typing import Any

from vacancy_aggregator.skills.registry import key


def registry_categories(data: Any) -> list[dict[str, Any]]:
    """The categories of a raw `skills.yaml` (before 018) with their skills, in registry order:
    `[{name, en, skills}]`. Anything malformed is skipped."""
    if not isinstance(data, dict):
        return []
    out: dict[str, dict[str, Any]] = {}
    for item in data.get("categories") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            name = " ".join(item["name"].split())
            en = item.get("en")
            en = " ".join(en.split()) if isinstance(en, str) and en.strip() else None
            out.setdefault(key(name), {"name": name, "en": en, "skills": []})
    for skill in data.get("skills") or []:
        if not isinstance(skill, dict) or not isinstance(skill.get("name"), str):
            continue
        name = " ".join(skill["name"].split())
        for category in skill.get("categories") or []:
            if isinstance(category, str) and key(category) in out:
                skills = out[key(category)]["skills"]
                if name not in skills:
                    skills.append(name)
    return list(out.values())


def profile_is_legacy(doc: dict[str, Any]) -> bool:
    return "skill_categories" not in doc or "hidden_skills" in doc or "skill_order" in doc


def upgrade_profile(doc: dict[str, Any], categories: list[dict[str, Any]] | None) -> dict[str, Any]:
    """`categories` — `registry_categories()`; None — the profile keeps (or gets no) categories
    and an old `skill_order` is dropped (a reader before the migration)."""
    doc = dict(doc)
    hidden = doc.pop("hidden_skills", None) or []
    order = doc.pop("skill_order", None) or []
    if hidden:
        options = {k: dict(v) for k, v in (doc.get("skill_options") or {}).items()}
        for skill in hidden:
            own = next((k for k in options if key(k) == key(skill)), skill)
            options[own] = {**options.get(own, {}), "hide_in_skills": True}
        doc["skill_options"] = options
    if "skill_categories" not in doc and categories is not None:
        at = {key(s): i for i, s in enumerate(order)}
        doc["skill_categories"] = [
            {
                "id": c["name"],  # the variants' `skill_order` keys stay valid
                "name": {"ru": c["name"], **({"en": c["en"]} if c.get("en") else {})},
                "skills": sorted(
                    c["skills"], key=lambda s: (at.get(key(s), len(at)), s.casefold())
                ),
            }
            for c in categories
        ]
    return doc


def overrides_are_legacy(doc: dict[str, Any]) -> bool:
    return "excluded_skills" in doc or "hidden_skills" in doc or "extra_skills" in doc


def upgrade_overrides(doc: dict[str, Any]) -> dict[str, Any]:
    if not overrides_are_legacy(doc):
        return doc
    doc = dict(doc)
    excluded = doc.pop("excluded_skills", None) or {}
    hidden = doc.pop("hidden_skills", None) or {}
    skills = {k: dict(v) for k, v in (doc.get("skills") or {}).items()}

    def entry(skill: str) -> dict[str, Any]:
        own = next((k for k in skills if key(k) == key(skill)), skill)
        return skills.setdefault(own, {})

    for skill, on in excluded.items():
        entry(skill)["exclude"] = bool(on)
    excluded_on = {key(s) for s, on in excluded.items() if on}
    for skill, on in hidden.items():
        if key(skill) not in excluded_on:
            entry(skill)["hide_in_skills"] = bool(on)
    extra = doc.pop("extra_skills", None) or {}
    if any(extra.values()):
        core = dict(doc.get("core_skills") or {})
        for skill, on in extra.items():
            if not on:
                continue
            own = next((k for k in core if key(k) == key(skill)), skill)
            core[own] = True
            entry(skill).setdefault("hide_in_skills", False)
        doc["core_skills"] = core
    if skills:
        doc["skills"] = skills
    return doc
