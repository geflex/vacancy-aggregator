"""«My skills» a vacancy's skills are matched with (spec 011 §6.1). Pure.

«Mine» — years of experience by skill key: from the profile (009 §8) or from what a variant
claims (§6.1); a core skill out of the stacks is claimed without years (018 §3.6). The score
itself — weighted coverage, 0…100 — is computed by the database (§6.2, §6.8:
`domain.skill_match`, function `va_skill_match`); `Match` is its result.
"""

from datetime import date

from pydantic import BaseModel

from vacancy_aggregator.cv.model import Profile
from vacancy_aggregator.cv.resolve import Resolution, _interval, union_months
from vacancy_aggregator.cv.skills import my_skills
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key

# The weights of a required and an optional skill (§6.2), as in `va_skill_match`.
REQUIRED, OPTIONAL = 1.0, 0.5

# Skill key (`skills.registry.key` of the canonical name) → years; None (or 0) — without years.
type Experience = dict[str, float | None]


class Short(BaseModel):
    name: str
    years: float
    min_years: float


class Match(BaseModel):
    score: int  # 0…100
    missing: list[str]  # required skills I do not have
    short: list[Short]  # skills with less experience than asked


def skill_key(name: str, registry: Registry) -> str | None:
    """The match key of a skill name; None for a «not a skill» (007 §3.2) — it is not claimed
    (011 §6.1). The `NOT_SKILL` marker must never get here as a key: it holds a NUL character,
    which `jsonb` cannot store (feed and `cv-matches` would fail)."""
    canonical = registry.canonical(name)
    if canonical == NOT_SKILL:
        return None
    return key(canonical or name)


def profile_experience(profile: Profile, registry: Registry, today: date) -> Experience:
    """«My skills» of the profile: stacks with their experience and the core skills."""
    out: Experience = {}
    excluded = {key(s) for s, o in profile.skill_options.items() if o.exclude}
    for skill in my_skills(profile, today):
        if key(skill.name) in excluded:  # spec 018 §3.2
            continue
        if (k := skill_key(skill.name, registry)) is None:
            continue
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
            if (k := skill_key(skill, registry)) is not None:
                periods.setdefault(k, []).append(interval)
    out: Experience = {k: union_months(v) / 12 for k, v in periods.items()}
    for skill in cv.core_skills:
        if (k := skill_key(skill, registry)) is not None:
            out.setdefault(k, None)
    for skill in cv.excluded_from_match:  # spec 018 §3.2
        if (k := skill_key(skill, registry)) is not None:
            out.pop(k, None)
    return out
