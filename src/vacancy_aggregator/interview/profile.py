"""The resume's experience in the question's prompt (spec 026 §4.1). Pure.

`none` — nothing; `years` — the years of the topic; `full` — the years, the companies whose stack
has the topic (name, period, positions) and the achievements with it. No contacts, no name, no
other sections of the profile in any mode.
"""

from datetime import date
from typing import Literal

from vacancy_aggregator.cv.match import Experience, profile_experience
from vacancy_aggregator.cv.model import Profile, Text
from vacancy_aggregator.skills.registry import Registry, key

type ProfileContext = Literal["none", "years", "full"]


def _text(value: Text | None) -> str:
    if value is None:
        return ""
    return value.get("ru") or value.get("en") or ""


def _years(value: float) -> str:
    n = round(value, 1)
    shown = f"{n:g}".replace(".", ",")
    whole = int(n)
    if n != whole:
        word = "года"
    elif whole % 10 == 1 and whole % 100 != 11:
        word = "год"
    elif whole % 10 in (2, 3, 4) and whole % 100 not in (12, 13, 14):
        word = "года"
    else:
        word = "лет"
    return f"{shown} {word}"


def years_line(topic: str, mine: Experience) -> str:
    k = key(topic)
    if k not in mine:
        return f"{topic}: нет опыта по резюме"
    years = mine[k]
    if not years:
        return f"{topic}: есть в резюме, без указания лет"
    return f"{topic}: {_years(years)}"


def _canonical(name: str, registry: Registry) -> str:
    return key(registry.canonical(name) or name)


def experience_text(
    mode: ProfileContext,
    topic: str,
    profile: Profile,
    registry: Registry,
    today: date,
    limit: int,
) -> str | None:
    """The topic's experience for the prompt; None — nothing to send."""
    if mode == "none":
        return None
    mine = profile_experience(profile, registry, today)
    lines = [years_line(topic, mine)]
    if mode == "full" and key(topic) in mine:
        k = key(topic)
        for company in profile.companies:
            in_stack = any(_canonical(s, registry) == k for s in company.stack)
            achievements = [
                _text(a.text)
                for a in company.achievements
                if any(_canonical(s, registry) == k for s in a.skills) and _text(a.text)
            ]
            if not in_stack and not achievements:
                continue
            positions = [
                _text(p.title) or _text(profile.levels[p.level].position) for p in company.positions
            ]
            period = f"{company.start} — {company.end or 'н. в.'}"
            head = f"- {company.name}, {period}"
            if titles := ", ".join(t for t in positions if t):
                head += f", {titles}"
            lines.append(head)
            lines.extend(f"  - {text}" for text in achievements)
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
