"""Skills from the resume: mine with experience (spec 009 §8) and a vacancy's against a variant
(§4.4). Pure."""

from collections import defaultdict
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from vacancy_aggregator.cv.model import Overrides, Profile
from vacancy_aggregator.cv.resolve import Resolution, _interval, union_months
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key


class MySkill(BaseModel):
    name: str
    months: int
    years: float
    hidden: bool  # not shown in «Навыки» by default
    core: bool  # a core skill of the profile (spec 010 §6)


def my_skills(profile: Profile, today: date) -> list[MySkill]:
    """Every skill of the profile's stacks with the union of its companies' periods, and the core
    skills — the whole experience if no stack has them; by experience, longest first."""
    periods: dict[str, list[tuple[int, int]]] = defaultdict(list)
    names: dict[str, str] = {}
    for company in profile.companies:
        for skill in company.stack:
            names.setdefault(key(skill), skill)
            periods[key(skill)].append(_interval(company, today))
    core = {key(s) for s in profile.core_skills}
    everything = [_interval(c, today) for c in profile.companies]
    for skill in profile.core_skills:
        if key(skill) not in names:
            names[key(skill)] = skill
            periods[key(skill)] = everything
    hidden = {key(s) for s, o in profile.skill_options.items() if o.hide_in_skills}
    out = []
    for k, name in names.items():
        months = union_months(periods[k])
        out.append(
            MySkill(
                name=name,
                months=months,
                years=round(months / 12, 1),
                hidden=k in hidden,
                core=k in core,
            )
        )
    return sorted(out, key=lambda s: (-s.months, s.name.casefold()))


type SkillStatus = Literal["in_cv", "extra", "hidden", "core", "in_profile", "none"]


class VacancySkill(BaseModel):
    name: str  # the vacancy's (canonical if the registry knows it)
    status: SkillStatus
    # for `hidden`: excluded / hidden / stack_hidden / removed / no_category; `core` (no mention,
    # spec 018 §3.6) may be `excluded` too
    reasons: list[str] = []


def vacancy_skills(
    names: list[str],
    *,
    profile: Profile,
    overrides: dict[str, Any],
    resolution: Resolution,
    registry: Registry,
) -> list[VacancySkill]:
    """The vacancy's skills against the variant (spec §4.4): in the resume / in the resume
    without experience / in the experience but not shown / in the profile only / no experience."""
    o = Overrides.model_validate(overrides)
    cv = resolution.cv
    shown = {key(s) for group in cv.skills for s in group.names}
    extra = {key(s) for s in cv.extra_skills}
    included_ids = {c.id for c in cv.companies}
    included_stack: set[str] = set()
    profile_stack: set[str] = set()
    for company in profile.companies:
        stack = {key(s) for s in company.stack}
        profile_stack |= stack
        if company.id in included_ids:
            own = (o.companies or {}).get(company.id)
            changes = (own.stack if own else None) or {}
            included_stack |= stack | {key(s) for s, on in changes.items() if on}
    options: dict[str, dict[str, bool | str]] = {}
    for values in (profile.skill_options, o.skills or {}):
        for skill, own in values.items():
            options.setdefault(key(skill), {}).update(own.model_dump(exclude_none=True))
    in_stacks = {key(s) for c in cv.companies for s in c.skills}  # before hiding
    in_category = {key(s) for c in profile.skill_categories for s in c.skills}
    core = {key(s) for s in cv.core_skills}

    out: list[VacancySkill] = []
    seen: set[str] = set()
    for raw in names:
        canonical = registry.canonical(raw)
        if canonical == NOT_SKILL:
            continue
        name = canonical or " ".join(raw.split())
        k = key(name)
        if not k or k in seen:
            continue
        seen.add(k)
        excluded = ["excluded"] if options.get(k, {}).get("exclude") else []
        if k in extra:
            out.append(VacancySkill(name=name, status="extra", reasons=excluded))
        elif k in shown:
            out.append(VacancySkill(name=name, status="in_cv", reasons=excluded))
        elif k in core:
            out.append(VacancySkill(name=name, status="core", reasons=excluded))
        elif k in included_stack:
            reasons = list(excluded)
            own = options.get(k, {})
            if not excluded and own.get("hide_in_skills"):
                reasons.append("hidden")
            if not excluded and own.get("hide_in_stacks"):
                reasons.append("stack_hidden")
            elif not excluded and k not in in_stacks:
                reasons.append("removed")
            if k not in in_category:
                reasons.append("no_category")
            out.append(VacancySkill(name=name, status="hidden", reasons=reasons))
        elif k in profile_stack:
            out.append(VacancySkill(name=name, status="in_profile", reasons=excluded))
        else:
            out.append(VacancySkill(name=name, status="none", reasons=excluded))
    return out
