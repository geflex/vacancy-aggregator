"""Duplicate candidates of the vacancy card (spec 042 §3–§4).

Text candidates come from the stored similar pairs (spec 004 §2). Skill candidates are computed
on the fly: vacancies of the same company of the registry (spec 021) scored by the Dice coefficient
of their canonical skill sets (§4.2). Pairs marked «Не дубль» (`link_rejections`, spec 004 §3.4)
are left out of both. Nothing is stored, and skills never link anything by themselves.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.companies import registry
from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.db.models import LinkRejection, Vacancy
from vacancy_aggregator.domain import groups
from vacancy_aggregator.similarity.search import Similar, find_similar, is_stale

COMMON_LIMIT = 10  # skill names in one answer (§6)


@dataclass(frozen=True)
class Counts:
    linked: int
    pending: int
    text: int
    skills: int


@dataclass(frozen=True)
class SkillCandidate:
    vacancy_id: int
    similarity: float
    common: tuple[str, ...]


@dataclass(frozen=True)
class Found:
    counts: Counts
    text: list[Similar]
    skills: list[SkillCandidate]
    text_stale: bool


def _key(name: str) -> str:
    return name.strip().casefold()


def _strings(value: Any) -> list[str]:
    """A list field as strings: a scalar is a list of one, empty values are dropped."""
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values if v not in (None, "")]


def skill_names(metadata: dict[str, Any]) -> list[str]:
    """Canonical skill names in the set's order, without blanks and case/space twins (§4.2)."""
    raw = metadata.get("skills")
    values = raw if isinstance(raw, list) else [raw] if raw else []
    names: dict[str, str] = {}
    for item in values:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            names.setdefault(_key(name), name.strip())
    return list(names.values())


def dice(a: Iterable[str], b: Iterable[str]) -> float:
    """Dice coefficient of two skill sets; 0 when either one is empty (§4.2)."""
    left = {_key(name) for name in a if name.strip()}
    right = {_key(name) for name in b if name.strip()}
    if not left or not right:
        return 0.0
    return 2 * len(left & right) / (len(left) + len(right))


def passes_filters(
    *,
    grade: Any,
    other_grade: Any,
    roles: Any,
    other_roles: Any,
    skip_other_grade: bool,
    skip_other_role: bool,
) -> bool:
    """Another grade/role is dropped only when both sides have the value (§4.2)."""
    if skip_other_grade:
        mine = str(grade).strip().casefold() if grade not in (None, "") else ""
        theirs = str(other_grade).strip().casefold() if other_grade not in (None, "") else ""
        if mine and theirs and mine != theirs:
            return False
    if skip_other_role:
        my_roles = {_key(r) for r in _strings(roles) if r.strip()}
        their_roles = {_key(r) for r in _strings(other_roles) if r.strip()}
        if my_roles and their_roles and not my_roles & their_roles:
            return False
    return True


async def _rejected(session: AsyncSession, vacancy_id: int) -> set[int]:
    """Vacancies of the pairs marked «Не дубль» with this one, in both directions."""
    stmt = (
        select(LinkRejection.other_id)
        .where(LinkRejection.vacancy_id == vacancy_id)
        .union(select(LinkRejection.vacancy_id).where(LinkRejection.other_id == vacancy_id))
    )
    return set(await session.scalars(stmt))


async def _skills(
    session: AsyncSession,
    vacancy: Vacancy,
    *,
    threshold: float,
    skip_other_grade: bool,
    skip_other_role: bool,
    rejected: set[int],
) -> list[SkillCandidate]:
    """Vacancies of the same registry company above the skills threshold, best first."""
    raw = vacancy.effective_metadata.get("company")
    if not isinstance(raw, str) or not raw.strip():
        return []
    ref = (await registry.refs_of(session, [raw])).get(raw)
    if ref is None:  # not in the registry: nothing to compare by (§4.2)
        return []
    stmt = select(Vacancy.id, Vacancy.effective_metadata).where(
        registry.vacancy_norm(Vacancy).in_(registry.norms_of_companies([ref.id])),
        Vacancy.group_id != vacancy.group_id,
    )
    if rejected:
        stmt = stmt.where(Vacancy.id.not_in(rejected))
    mine = skill_names(vacancy.effective_metadata)
    grade, roles = (
        vacancy.effective_metadata.get("seniority"),
        (vacancy.effective_metadata.get("specialization")),
    )
    found: list[SkillCandidate] = []
    for row in await session.execute(stmt):
        metadata = row.effective_metadata
        theirs = skill_names(metadata)
        score = dice(mine, theirs)
        if score + 1e-9 < threshold:
            continue
        if not passes_filters(
            grade=grade,
            other_grade=metadata.get("seniority"),
            roles=roles,
            other_roles=metadata.get("specialization"),
            skip_other_grade=skip_other_grade,
            skip_other_role=skip_other_role,
        ):
            continue
        theirs_keys = {_key(name) for name in theirs}
        common = [name for name in mine if _key(name) in theirs_keys][:COMMON_LIMIT]
        found.append(SkillCandidate(row.id, round(score, 4), tuple(common)))
    found.sort(key=lambda c: (-c.similarity, c.vacancy_id))
    return found


async def find(
    session: AsyncSession,
    vacancy: Vacancy,
    dedup: DedupSettings,
    *,
    text_threshold: float,
    skills_threshold: float,
    skip_other_grade: bool,
    skip_other_role: bool,
) -> Found:
    """Everything the duplicates tab and the counters show (§3.4, §6)."""
    rejected = await _rejected(session, vacancy.id)
    text_stale = is_stale(vacancy, dedup)
    text = [
        s
        for s in await find_similar(
            session,
            vacancy.id,
            threshold=text_threshold,
            limit=dedup.max_candidates,
            dedup=dedup,
        )
        if s.vacancy_id not in rejected
    ]
    members = await groups.members(session, vacancy.group_id)
    skills = await _skills(
        session,
        vacancy,
        threshold=skills_threshold,
        skip_other_grade=skip_other_grade,
        skip_other_role=skip_other_role,
        rejected=rejected,
    )
    counts = Counts(
        linked=len(members) - 1,
        pending=sum(1 for m in members if m.link_pending),
        text=len(text),
        skills=len(skills),
    )
    return Found(counts=counts, text=text, skills=skills, text_stale=text_stale)
