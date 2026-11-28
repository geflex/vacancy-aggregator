"""The skill match score in the database (spec 011 §6.8, backlog B86).

Postgres scores (`va_skill_match`, migration 0034); Python only passes «my skills» — skill key →
years (`cv.match.Experience`) — as a `jsonb` parameter. One implementation for the feed's badge,
sorting and filter, the vacancy page, `cv-matches` and the analyst.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import bindparam, func, select, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import LateralFromClause

from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.cv.match import Experience, Match
from vacancy_aggregator.db.models import Vacancy, VacancyGroup

__all__ = [
    "FEW_SKILLS",
    "match_floor",
    "match_of",
    "page_matches",
    "position_match",
    "score_against",
]

# The weight the missing skills are divided by at least, with «few skills» on (spec 011 §6.2).
FEW_SKILLS = 4.0


def match_floor(settings: Settings) -> float:
    """`floor` of `va_skill_match` by the settings (spec 011 §6.2): 4 or 0 — off."""
    return FEW_SKILLS if settings.ranking.soften_few_skills else 0.0


def _known(mine: Experience) -> Experience:
    """The skills `jsonb` can hold: a key with a NUL character is dropped — one such key would
    fail the whole query (feed, `cv-matches`)."""
    return {k: v for k, v in mine.items() if "\x00" not in k}


def _mine(mine: Experience) -> Any:
    return bindparam(None, _known(mine), type_=JSONB)


def match_of(
    skills: Any, mine: Experience, floor: float, name: str = "skill_match"
) -> LateralFromClause:
    """`LATERAL va_skill_match(skills, mine, floor)` — columns `score`, `missing`, `short`; no
    row without a score. Join it with `isouter=True` to keep the vacancies without one."""
    return (
        func.va_skill_match(skills, _mine(mine), floor)
        .table_valued("score", "missing", "short")
        .lateral(name)
    )


def position_match(mine: Experience, floor: float) -> LateralFromClause:
    """The score of the vacancy's position (spec 011 §6.6), for a select over `VacancyGroup`."""
    return match_of(VacancyGroup.merged["skills"], mine, floor)


def _match(row: Any) -> Match | None:
    if row.score is None:
        return None
    return Match(score=row.score, missing=row.missing, short=row.short)


async def page_matches(
    session: AsyncSession, vacancy_ids: Iterable[int], mine: Experience, floor: float
) -> dict[int, Match | None]:
    """The scores of these vacancies, by their positions' skills; none — mine are empty."""
    ids = list(vacancy_ids)
    if not mine or not ids:
        return {}
    match = position_match(mine, floor)
    rows = await session.execute(
        select(Vacancy.id, match.c.score, match.c.missing, match.c.short)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .join(match, true(), isouter=True)
        .where(Vacancy.id.in_(ids))
    )
    out: dict[int, Match | None] = dict.fromkeys(ids)
    out.update({r.id: _match(r) for r in rows})
    return out


async def score_against(
    session: AsyncSession, skills: Any, mines: list[Experience], floor: float
) -> list[Match | None]:
    """One vacancy's `skills` against each of `mines` (the profile, variants, documents…), in
    one query; None for empty skills of mine, as in the feed."""
    if not mines:
        return []
    each = (
        func.jsonb_array_elements(bindparam(None, [_known(m) for m in mines], type_=JSONB))
        .table_valued("value", with_ordinality="i")
        .render_derived("each")
    )
    match = (
        func.va_skill_match(bindparam(None, skills, type_=JSONB), each.c.value, floor)
        .table_valued("score", "missing", "short")
        .lateral("m")
    )
    rows = await session.execute(
        select(each.c.i, match.c.score, match.c.missing, match.c.short)
        .select_from(each)
        .join(match, true(), isouter=True)
        .order_by(each.c.i)
    )
    return [_match(r) for r in rows]
