"""The skill match views of the analyst (spec 025 §3.1, 011 §6.8).

The views `analyst.vacancy_match`, `vacancy_missing_skills`, `vacancy_short_skills` score every
vacancy in the database (`va_skill_match`, as the feed's badge ranked by the profile) against
«my skills», which reach the query in one transaction setting.
"""

import json

from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.match import Experience
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.skills.registry import Registry

VIEWS = frozenset({"vacancy_match", "vacancy_missing_skills", "vacancy_short_skills"})
# Read by the views (migration 0034): my skills and the score's floor (spec 011 §6.2).
SETTING, FLOOR = "va.match_mine", "va.match_floor"


async def match_settings(
    session: AsyncSession,
    registry: Registry,
    views: frozenset[str],
    mine: Experience | None = None,
    floor: float = 0.0,
) -> dict[str, str]:
    """The settings for the match views if the query reads any of them. `mine` — the
    experience to score by; by default the profile's. An empty profile — no scores, as in the
    feed. `floor` — as in the feed (`skill_match.match_floor`)."""
    if not views & VIEWS:
        return {}
    if mine is None:
        mine = await ranking_experience(session, registry)
    return {SETTING: json.dumps(mine, ensure_ascii=False), FLOOR: str(floor)}
