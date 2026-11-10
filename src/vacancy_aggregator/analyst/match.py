"""The skill match views of the analyst (spec 025 §3.1).

The score is computed in Python, as the feed's badge ranked by the profile: the position's skills
(011 §6.6) against the profile's experience. It reaches the query as transaction settings, which
the views `analyst.vacancy_match`, `vacancy_missing_skills`, `vacancy_short_skills` read.
"""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.cv.match import Experience, match
from vacancy_aggregator.db.models import Vacancy, VacancyGroup
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.skills.registry import Registry

# view → transaction setting it reads (migration 0026)
SETTINGS = {
    "vacancy_match": "va.match_scores",
    "vacancy_missing_skills": "va.match_missing",
    "vacancy_short_skills": "va.match_short",
}


async def match_settings(
    session: AsyncSession,
    registry: Registry,
    views: frozenset[str],
    mine: Experience | None = None,
) -> dict[str, str]:
    """The settings for the match views the query reads; none if it reads none of them.
    `mine` — the experience to score by; by default the profile's."""
    wanted = [view for view in SETTINGS if view in views]
    if not wanted:
        return {}
    if mine is None:
        mine = await ranking_experience(session, registry)
    rows: dict[str, list[list[object]]] = {view: [] for view in SETTINGS}
    if mine:  # an empty profile: no scores, as in the feed (011 §6.3)
        positions = await session.execute(
            select(Vacancy.id, VacancyGroup.merged).join(
                VacancyGroup, VacancyGroup.id == Vacancy.group_id
            )
        )
        for vacancy_id, merged in positions:
            found = match((merged or {}).get("skills"), mine, registry)
            if found is None:
                continue
            rows["vacancy_match"].append([vacancy_id, found.score])
            rows["vacancy_missing_skills"] += [[vacancy_id, s] for s in found.missing]
            rows["vacancy_short_skills"] += [
                [vacancy_id, s.name, s.years, s.min_years] for s in found.short
            ]
    return {SETTINGS[view]: json.dumps(rows[view], ensure_ascii=False) for view in wanted}
