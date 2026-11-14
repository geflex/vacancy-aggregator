"""A variant's «Навыки» groups: the profile's with the variant's overrides (spec 018 §3.8)."""

from vacancy_aggregator.cv.model import CategoryOverride, Overrides, SkillCategory, Text
from vacancy_aggregator.skills.registry import key


def _skills(base: list[str], changes: dict[str, bool] | None) -> list[str]:
    removed = {key(s) for s, on in (changes or {}).items() if not on}
    out: dict[str, str] = {}
    for skill in [*base, *(s for s, on in (changes or {}).items() if on)]:
        if key(skill) not in removed:
            out.setdefault(key(skill), skill)
    return list(out.values())


def _name(base: Text, own: Text | None) -> Text:
    if own is None:
        return base
    return Text(ru=own.get("ru") or base.ru, en=own.get("en") or base.en)


def orphan_groups(categories: list[SkillCategory], overrides: Overrides) -> list[str]:
    """Overrides of a group gone from the profile: not in it and without a name of their own."""
    ids = {c.id for c in categories}
    return [
        cid
        for cid, own in (overrides.skill_categories or {}).items()
        if cid not in ids and (own.name is None or own.name.empty)
    ]


def variant_categories(
    categories: list[SkillCategory], overrides: Overrides
) -> list[SkillCategory]:
    """The groups shown in the variant, in its order: listed in `category_order` first, then the
    profile's, then the variant's own."""
    own = overrides.skill_categories or {}
    out: dict[str, SkillCategory] = {}
    for category in categories:
        o = own.get(category.id) or CategoryOverride()
        # Off by default in the profile — only where a variant includes it (spec 009 §3.1).
        if (o.include if o.include is not None else not category.off_by_default) is False:
            continue
        out[category.id] = SkillCategory(
            id=category.id,
            name=_name(category.name, o.name),
            skills=_skills(category.skills, o.skills),
        )
    ids = {c.id for c in categories}
    for cid, o in own.items():
        if cid in ids or o.include is False or o.name is None or o.name.empty:
            continue
        out[cid] = SkillCategory(id=cid, name=o.name, skills=_skills([], o.skills))
    first = [cid for cid in dict.fromkeys(overrides.category_order or []) if cid in out]
    return [out[cid] for cid in first] + [c for cid, c in out.items() if cid not in first]
