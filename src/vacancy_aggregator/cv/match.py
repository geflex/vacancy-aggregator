"""How well a vacancy's skills match mine (spec 011 §6, backlog B39). Pure.

«Mine» — years of experience by skill key: from the profile (009 §8) or from what a variant
claims (§6.1). A vacancy's skill weighs 1 (required) or 0.5 (optional) and is covered 0…1 by
the experience against its `min_years`; the score is the weighted coverage, 0…100. A skill
without years (a core skill out of the stacks, 018 §3.6) covers 1 when no years are asked and
0.5 when they are.
"""

from datetime import date
from typing import Any

from pydantic import BaseModel

from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.resolve import Resolution, _interval, union_months
from vacancy_aggregator.cv.skills import my_skills
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key

REQUIRED, OPTIONAL = 1.0, 0.5
# A skill without years against a vacancy that asks for some (018 §3.6).
WITHOUT_YEARS = 0.5

type Experience = dict[str, float | None]  # skill key → years; None (or 0) — without years


class Short(BaseModel):
    name: str
    years: float
    min_years: float


class Match(BaseModel):
    score: int  # 0…100
    missing: list[str]  # required skills I do not have
    short: list[Short]  # skills with less experience than asked


def _canonical_key(name: str, registry: Registry) -> str:
    return key(registry.canonical(name) or name)


def profile_experience(profile: Profile, registry: Registry, today: date) -> Experience:
    """«My skills» of the profile: stacks with their experience and the core skills."""
    out: Experience = {}
    excluded = {key(s) for s, o in profile.skill_options.items() if o.exclude}
    for skill in my_skills(profile, today):
        if key(skill.name) in excluded:  # spec 018 §3.2
            continue
        k = _canonical_key(skill.name, registry)
        out[k] = longer(out.get(k), None if skill.months is None else skill.months / 12)
    return out


def longer(a: float | None, b: float | None) -> float | None:
    """Of two experiences of one skill: years over none."""
    if a is None or b is None:
        return b if a is None else a
    return max(a, b)


def variant_experience(
    profile: Profile, resolution: Resolution, registry: Registry, today: date
) -> Experience:
    """What a variant claims (§6.1): the stacks of its companies as edited by it and its core
    skills (by those stacks or without years, 018 §3.6)."""
    cv = resolution.cv
    companies = {c.id: c for c in profile.companies}
    periods: dict[str, list[tuple[int, int]]] = {}
    for shown in cv.companies:
        company = companies.get(shown.id)
        if company is None:
            continue
        interval = _interval(company, today)
        for skill in shown.skills:
            periods.setdefault(_canonical_key(skill, registry), []).append(interval)
    out: Experience = {k: union_months(v) / 12 for k, v in periods.items()}
    for skill in cv.core_skills:
        out.setdefault(_canonical_key(skill, registry), None)
    for skill in cv.excluded_from_match:  # spec 018 §3.2
        out.pop(_canonical_key(skill, registry), None)
    return out


def _coverage(years: float | None, min_years: float | None) -> float:
    if not min_years:
        return 1.0
    if not years:
        return WITHOUT_YEARS
    return min(1.0, years / min_years)


def match(skills: Any, mine: Experience, registry: Registry) -> Match | None:
    """The vacancy's `skills` metadata against mine; None — the vacancy has no skills."""
    if not isinstance(skills, list):
        return None
    total = covered = 0.0
    missing: list[str] = []
    short: list[Short] = []
    seen: set[str] = set()
    for item in skills:
        raw = item.get("name") if isinstance(item, dict) else item
        if not isinstance(raw, str) or not raw.strip():
            continue
        canonical = registry.canonical(raw)
        if canonical == NOT_SKILL:
            continue
        name = canonical or " ".join(raw.split())
        k = key(name)
        if k in seen:
            continue
        seen.add(k)
        optional = isinstance(item, dict) and bool(item.get("optional"))
        min_years = item.get("min_years") if isinstance(item, dict) else None
        min_years = float(min_years) if isinstance(min_years, int | float) else None
        weight = OPTIONAL if optional else REQUIRED
        total += weight
        if k not in mine:
            if not optional:
                missing.append(name)
            continue
        years = mine[k]
        coverage = _coverage(years, min_years)
        covered += weight * coverage
        if years and min_years and coverage < 1:
            short.append(Short(name=name, years=round(years, 1), min_years=min_years))
    if not total:
        return None
    return Match(score=round(100 * covered / total), missing=missing, short=short)
