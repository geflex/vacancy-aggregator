"""Resume directions (spec 031): a direction is applied to the profile before a variant is
resolved — the profile → direction → parents → variant order of §4.1 then needs nothing else
from the resolution. Pure, on models."""

from typing import Any

from vacancy_aggregator.cv.categories import _name, _skills
from vacancy_aggregator.cv.model import (
    LEVELS,
    CategoryOverride,
    Company,
    Direction,
    Level,
    Overrides,
    Position,
    Profile,
    SkillCategory,
    SkillOptions,
    Text,
)
from vacancy_aggregator.skills.registry import key


def direction_id(profile: Profile, overrides: Overrides) -> str | None:
    """The variant's direction: its own (or inherited, `overrides` being merged), else the base."""
    if overrides.direction is not None:
        return overrides.direction
    base = profile.base_direction
    return base.id if base else None


def merge_options(
    base: dict[str, SkillOptions], over: dict[str, SkillOptions]
) -> dict[str, SkillOptions]:
    """Skill options over others, field by field, by `key`; names of `base` are kept."""
    names = {key(s): s for s in base}
    out = {key(s): o.model_dump(exclude_none=True) for s, o in base.items()}
    for skill, options in over.items():
        names.setdefault(key(skill), skill)
        out.setdefault(key(skill), {}).update(options.model_dump(exclude_none=True))
    return {names[k]: SkillOptions(**v) for k, v in out.items()}


def apply_categories(
    categories: list[SkillCategory],
    own: dict[str, CategoryOverride],
    order: list[str] | None,
) -> list[SkillCategory]:
    """The profile's groups with a direction's overrides (spec 018 §3.8): unlike a variant's, a
    group turned off stays — off by default, so a variant can include it."""
    out: dict[str, SkillCategory] = {}
    for category in categories:
        o = own.get(category.id) or CategoryOverride()
        include = o.include if o.include is not None else not category.off_by_default
        out[category.id] = SkillCategory(
            id=category.id,
            name=_name(category.name, o.name),
            skills=_skills(category.skills, o.skills),
            off_by_default=not include,
        )
    for cid, o in own.items():
        if cid in out or o.name is None or o.name.empty:
            continue
        out[cid] = SkillCategory(
            id=cid, name=o.name, skills=_skills([], o.skills), off_by_default=o.include is False
        )
    first = [cid for cid in dict.fromkeys(order or []) if cid in out]
    return [out[cid] for cid in first] + [c for cid, c in out.items() if cid not in first]


def _about(profile: Profile, direction: Direction) -> tuple[Text, dict[Level, Text]]:
    """`about` and `about_by_level` such that «level, then general» gives the direction's level
    text, its general one, the profile's level one, the profile's general one (§3.2)."""
    general = direction.about if direction.about and not direction.about.empty else None
    by_level: dict[Level, Text] = {}
    for level in LEVELS:
        own = direction.about_by_level.get(level)
        if own is not None and not own.empty:
            by_level[level] = own
        elif general is None and level in profile.about_by_level:
            by_level[level] = profile.about_by_level[level]
    return general or profile.about, by_level


def _position(position: Position, direction_id: str) -> Position:
    title = position.by_direction.get(direction_id)
    if title is None or title.empty:
        return Position(level=position.level, title=position.title)
    return Position(level=position.level, title=title)


def apply_direction(profile: Profile, direction_id: str | None) -> Profile:
    """The profile of a direction: an additional one's differences applied, positions titled for
    it; the base one (or none, or an unknown id) — the profile as it is."""
    direction = profile.direction(direction_id)
    base = profile.base_direction
    if direction is None or base is None or direction.id == base.id:
        return profile
    levels = {
        level: info.model_copy(
            update={"title": own.title}
            if (own := direction.levels.get(level)) and own.title and not own.title.empty
            else {}
        )
        for level, info in profile.levels.items()
    }
    about, about_by_level = _about(profile, direction)
    companies: list[Company] = [
        c.model_copy(update={"positions": [_position(p, direction.id) for p in c.positions]})
        for c in profile.companies
    ]
    update: dict[str, Any] = {
        "levels": levels,
        "about": about,
        "about_by_level": about_by_level,
        "skill_options": merge_options(profile.skill_options, direction.skill_options),
        "skill_categories": apply_categories(
            profile.skill_categories, direction.skill_categories, direction.category_order
        ),
        "companies": companies,
    }
    return profile.model_copy(update=update)
