"""«Сделать основным» and deleting a direction (spec 031 §3.4, §3.6): the profile and the variants
are rewritten so that every resume stays as it was. Pure: documents in, documents out."""

import copy
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from vacancy_aggregator.cv.directions import apply_direction, direction_id
from vacancy_aggregator.cv.model import (
    LEVELS,
    Direction,
    Lang,
    Level,
    Overrides,
    Position,
    Profile,
    SkillCategory,
    Text,
    merge,
)
from vacancy_aggregator.cv.resolve import DEFAULT_FILENAME, DEFAULT_LEVEL, resolve
from vacancy_aggregator.skills.registry import Registry, key


class DirectionError(ValueError):
    pass


@dataclass
class VariantDoc:
    """A variant as the operations see it: its own overrides, its parent and, at a chain's root,
    a snapshot base's overrides under it (spec 017 §5)."""

    own: dict[str, Any]
    parent: int | None = None
    base: dict[str, Any] = field(default_factory=dict)
    pinned: bool = False  # built on an old profile version: not touched


@dataclass
class Rewritten:
    profile: Profile
    variants: dict[int, dict[str, Any]]  # id → the new own overrides, only the changed ones


# --- helpers ---------------------------------------------------------------------------------


def _get(doc: dict[str, Any], path: list[str]) -> Any:
    value: Any = doc
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _set(doc: dict[str, Any], path: list[str], value: Any) -> None:
    for part in path[:-1]:
        doc = doc.setdefault(part, {})
    doc[path[-1]] = value


def _leaves(doc: dict[str, Any], path: list[str] | None = None) -> list[tuple[list[str], Any]]:
    """Paths to the values of an overrides document; a text and a list are one value."""
    out: list[tuple[list[str], Any]] = []
    for k, v in doc.items():
        at = [*(path or []), k]
        if isinstance(v, dict) and v and not set(v) <= {"ru", "en"}:
            out += _leaves(v, at)
        elif v is not None:
            out.append((at, v))
    return out


def _same(a: Text | None, b: Text | None) -> bool:
    def norm(t: Text | None) -> tuple[str | None, str | None]:
        return (t.get("ru"), t.get("en")) if t is not None else (None, None)

    return norm(a) == norm(b)


def _text(t: Text | None) -> Text | None:
    return t if t is not None and not t.empty else None


def _about_for(profile: Profile, level: Level) -> Text:
    return _text(profile.about_by_level.get(level)) or profile.about


def _diff(direction: Direction) -> dict[str, Any]:
    """A direction's differences as an overrides-like document, to merge one over another."""
    return direction.model_dump(mode="json", exclude_none=True, include=set(Direction._DIFFS))


def _ordered(variants: dict[int, VariantDoc]) -> list[int]:
    """Parents before children."""
    out: list[int] = []
    seen: set[int] = set()

    def visit(vid: int, path: tuple[int, ...] = ()) -> None:
        if vid in seen or vid in path:
            return
        parent = variants[vid].parent
        if parent is not None and parent in variants:
            visit(parent, (*path, vid))
        seen.add(vid)
        out.append(vid)

    for vid in variants:
        visit(vid)
    return out


def _inherited(vid: int, variants: dict[int, VariantDoc], own: dict[int, dict[str, Any]]) -> dict:
    chain: list[int] = []
    at = variants[vid].parent
    while at is not None and at in variants and at not in chain:
        chain.append(at)
        at = variants[at].parent
    root = chain[-1] if chain else vid
    return merge(variants[root].base, *(own[i] for i in reversed(chain)))


# --- a direction as differences from another profile --------------------------------------------


def _relative(target: Profile, base: Profile, keep: Direction) -> Direction:
    """A direction that, applied to `base`, gives the titles, «О себе», skill options and groups
    of `target` (`keep` — the id, specialization and spelling)."""
    levels: dict[str, Any] = {}
    for level in LEVELS:
        if not _same(target.levels[level].title, base.levels[level].title):
            levels[level] = {"title": target.levels[level].title.model_dump()}
    general = target.about if not _same(target.about, base.about) else None
    about_by_level: dict[str, Any] = {}
    for level in LEVELS:
        wanted = _about_for(target, level)
        got = general if general is not None else _about_for(base, level)
        if not _same(wanted, got):
            about_by_level[level] = wanted.model_dump()
    options: dict[str, dict[str, Any]] = {}
    old = {key(s): o for s, o in base.skill_options.items()}
    for skill, o in target.skill_options.items():
        was = old.get(key(skill))
        for name in ("exclude", "hide_in_skills", "hide_in_stacks", "alias"):
            empty: Any = "" if name == "alias" else False
            new_value = getattr(o, name)
            old_value = getattr(was, name) if was is not None else None
            if (new_value if new_value is not None else empty) != (
                old_value if old_value is not None else empty
            ):
                options.setdefault(skill, {})[name] = new_value if new_value is not None else empty
    for skill, was in base.skill_options.items():  # set in base, not in target at all
        if any(key(s) == key(skill) for s in target.skill_options):
            continue
        for name in ("exclude", "hide_in_skills", "hide_in_stacks", "alias"):
            if getattr(was, name):
                options.setdefault(skill, {})[name] = "" if name == "alias" else False
    groups, order = _relative_groups(target.skill_categories, base.skill_categories)
    return Direction.model_validate(
        {
            "id": keep.id,
            "specialization": keep.specialization,
            "title": keep.title.model_dump(),
            "levels": levels,
            "about": general.model_dump() if general is not None else None,
            "about_by_level": about_by_level,
            "skill_options": options,
            "skill_categories": groups,
            "category_order": order,
        }
    )


def _relative_groups(
    target: list[SkillCategory], base: list[SkillCategory]
) -> tuple[dict[str, Any], list[str] | None]:
    groups: dict[str, Any] = {}
    by_id = {c.id: c for c in base}
    for category in target:
        was = by_id.get(category.id)
        if was is None:
            groups[category.id] = {
                "name": category.name.model_dump(),
                "skills": dict.fromkeys(category.skills, True),
                **({"include": False} if category.off_by_default else {}),
            }
            continue
        own: dict[str, Any] = {}
        if category.off_by_default != was.off_by_default:
            own["include"] = not category.off_by_default
        if not _same(category.name, was.name):
            own["name"] = category.name.model_dump()
        now = {key(s) for s in category.skills}
        before = {key(s) for s in was.skills}
        skills = {s: False for s in was.skills if key(s) not in now}
        skills |= {s: True for s in category.skills if key(s) not in before}
        if skills:
            own["skills"] = skills
        if own:
            groups[category.id] = own
    for category in base:
        if all(c.id != category.id for c in target):
            groups[category.id] = {"include": False}
    ids = [c.id for c in target]
    natural = [c.id for c in base if c.id in ids] + [i for i in ids if i not in by_id]
    return groups, (ids if ids != natural else None)


def _spell(text: Text, direction: Direction | None) -> Text:
    """`{direction}` spelled out in each language (spec 031 §3.5)."""

    def spelled(value: str | None, lang: Lang) -> str | None:
        if value is None or "{direction}" not in value:
            return value
        return value.replace("{direction}", direction.spelling(lang) if direction else "")

    return Text(ru=spelled(text.ru, "ru"), en=spelled(text.en, "en"))


def _position_text(profile: Profile, position: Position) -> Text:
    return _text(position.title) or profile.levels[position.level].position


# --- «Сделать основным» ---------------------------------------------------------------------------


def make_base(profile: Profile, variants: dict[int, VariantDoc], new_base: str) -> Rewritten:
    """`new_base` becomes the base direction: its differences go into the profile, every other
    direction (the former base too) is rewritten against the new profile, positions swap their
    texts, roots without a direction get the former base explicitly (§3.4)."""
    old_base = profile.base_direction
    target = profile.direction(new_base)
    if old_base is None or target is None:
        raise DirectionError("направление не найдено")
    if target.id == old_base.id:
        raise DirectionError("направление уже основное")
    applied = apply_direction(profile, target.id)
    # Positions: the target's texts become the level's; the others keep theirs, or get the old
    # level text where the target changed it.
    companies = []
    for company, now in zip(profile.companies, applied.companies, strict=True):
        positions = []
        for was, became in zip(company.positions, now.positions, strict=True):
            by_direction = {k: v for k, v in was.by_direction.items() if k != target.id}
            if not _same(_position_text(profile, was), _position_text(profile, became)):
                old_text = _position_text(profile, was)
                for d in profile.directions:
                    if d.id != target.id and d.id not in by_direction:
                        by_direction[d.id] = old_text
            positions.append(
                Position(level=was.level, title=became.title, by_direction=by_direction)
            )
        companies.append(now.model_copy(update={"positions": positions}))
    others = [
        _relative(apply_direction(profile, d.id), applied, d)
        for d in profile.directions
        if d.id != target.id
    ]
    new_target = Direction(id=target.id, specialization=target.specialization, title=target.title)
    new_profile = applied.model_copy(
        update={"companies": companies, "directions": [new_target, *others]}
    )
    new_profile = Profile.model_validate(new_profile.model_dump(mode="json"))
    changed: dict[int, dict[str, Any]] = {}
    for vid, doc in variants.items():
        if doc.parent is not None or doc.pinned:
            continue
        if merge(doc.base, doc.own).get("direction") is None:
            changed[vid] = {**doc.own, "direction": old_base.id}
    return Rewritten(profile=new_profile, variants=changed)


# --- deleting -------------------------------------------------------------------------------------


def _position_expected(profile: Profile, o: Overrides, company_id: str) -> Text | None:
    """The position text a variant resolved against `profile` (already the direction's) shows."""
    company = next(c for c in profile.companies if c.id == company_id)
    override = (o.companies or {}).get(company_id)
    if override and _text(override.position_title):
        return override.position_title
    level = o.level or DEFAULT_LEVEL
    fitting = [p.level for p in company.positions if LEVELS.index(p.level) <= LEVELS.index(level)]
    manual = override.position if override else None
    if manual is None and not fitting:
        return None
    chosen: Level = manual if manual is not None else max(fitting, key=LEVELS.index)
    found = next((p for p in company.positions if p.level == chosen), None)
    title = _text(found.title) if found else None
    return title or profile.levels[chosen].position


def remove_direction(
    profile: Profile,
    variants: dict[int, VariantDoc],
    removed: str,
    registry: Registry,
    today: date,
) -> Rewritten:
    """The direction leaves the profile; the variants built on it get its differences as their
    own overrides, where nothing above them in the chain set them (§3.6)."""
    direction = profile.direction(removed)
    if direction is None:
        raise DirectionError("направление не найдено")
    base = profile.base_direction
    if base is not None and base.id == removed and len(profile.directions) > 1:
        raise DirectionError(
            "основное направление удаляется последним — сначала сделайте основным другое"
        )
    data = profile.model_dump(mode="json")
    data["directions"] = [d for d in data.get("directions", []) if d["id"] != removed]
    for company in data["companies"]:
        for position in company["positions"]:
            (position.get("by_direction") or {}).pop(removed, None)
        for achievement in company["achievements"]:
            tags = achievement.get("directions") or []
            if removed in tags:
                achievement["directions"] = [t for t in tags if t != removed]
                if not achievement["directions"]:  # it was only for the removed one
                    achievement["off_by_default"] = True
    new_profile = Profile.model_validate(data)
    applied_old = apply_direction(profile, removed)
    diff = _diff(direction)
    leaves = _leaves(
        {
            "skills": diff.get("skill_options") or {},
            "skill_categories": diff.get("skill_categories") or {},
            **({"category_order": direction.category_order} if direction.category_order else {}),
        }
    )
    old_own = {vid: copy.deepcopy(doc.own) for vid, doc in variants.items()}
    new_own = {vid: copy.deepcopy(doc.own) for vid, doc in variants.items()}
    new_base_id = new_profile.base_direction.id if new_profile.base_direction else None
    for vid in _ordered(variants):
        doc = variants[vid]
        if doc.pinned:
            continue
        merged_old = merge(_inherited(vid, variants, old_own), old_own[vid])
        o_old = Overrides.model_validate(merged_old)
        if direction_id(profile, o_old) != removed:
            continue
        own = new_own[vid]
        inherited = _inherited(vid, variants, new_own)
        if own.get("direction") == removed:
            del own["direction"]
        if merge(inherited, own).get("direction") not in (None, new_base_id):
            own["direction"] = new_base_id
        for path, value in leaves:
            if _get(merge(inherited, own), path) is None:
                _set(own, path, copy.deepcopy(value))
        level = o_old.level or DEFAULT_LEVEL
        merged_new = merge(inherited, own)
        o_new = Overrides.model_validate(merged_new)
        # Texts: `{direction}` is spelled out — the variant leaves the direction (§3.6).
        was = profile.direction(removed)
        becomes = new_profile.direction(direction_id(new_profile, o_new))
        wanted = _spell(_text(o_old.title) or applied_old.levels[level].title, was)
        got = _spell(_text(o_new.title) or new_profile.levels[level].title, becomes)
        if not _same(wanted, got):
            own["title"] = wanted.model_dump()
        wanted = _spell(_text(o_old.about) or _about_for(applied_old, level), was)
        got = _spell(_text(o_new.about) or _about_for(new_profile, level), becomes)
        if not _same(wanted, got):
            own["about"] = wanted.model_dump()
        for company in profile.companies:
            old_pos = _position_expected(applied_old, o_old, company.id)
            o_now = Overrides.model_validate(merge(inherited, own))
            new_pos = _position_expected(new_profile, o_now, company.id)
            if old_pos is None:
                continue
            spelled_pos = _spell(old_pos, was)
            if new_pos is None or not _same(spelled_pos, _spell(new_pos, becomes)):
                _set(own, ["companies", company.id, "position_title"], spelled_pos.model_dump())
        name = (o_old.layout and o_old.layout.filename) or DEFAULT_FILENAME
        if "{direction}" in name:
            spelled = name.replace("{direction}", was.spelling("en") if was else "")
            _set(own, ["layout", "filename"], spelled)
        # Achievements: whatever the tags changed is set by hand.
        before = resolve(profile, merged_old, registry, today).elements
        after = resolve(new_profile, merge(inherited, own), registry, today).elements
        for ref, state in before.items():
            parts = ref.split(".")
            if len(parts) != 4 or parts[2] != "achievements":
                continue
            now = after.get(ref)
            if now is not None and now.included != state.included:
                _set(
                    own,
                    ["companies", parts[1], "achievements", parts[3], "include"],
                    state.included,
                )
    changed = {
        vid: own
        for vid, own in new_own.items()
        if own != variants[vid].own and not variants[vid].pinned
    }
    return Rewritten(profile=new_profile, variants=changed)
