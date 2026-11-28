"""The vacancy to apply to inside a linked group (spec 052 §3.7).

The rule is fixed and checked by code: hh original, else a vacancy with contacts, else canonical.
Canonical is never changed.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.feed_review.links import is_hh

TargetReason = Literal["hh", "contacts", "canonical", "manual"]


@dataclass(frozen=True)
class Target:
    vacancy_id: int
    reason: TargetReason
    title: str
    source_id: str
    source_name: str
    platform: str
    url: str | None
    contacts: list[str] = field(default_factory=list)


def _contacts(vacancy: Vacancy) -> list[str]:
    value = (vacancy.effective_metadata or {}).get("contacts")
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return []


def _target(vacancy: Vacancy, source: Source, reason: TargetReason) -> Target:
    return Target(
        vacancy_id=vacancy.id,
        reason=reason,
        title=vacancy.effective_title,
        source_id=vacancy.source_id,
        source_name=source.name,
        platform=source.platform,
        url=vacancy.url,
        contacts=_contacts(vacancy),
    )


def choose(
    members: list[Vacancy],
    sources: dict[str, Source],
    group: VacancyGroup,
) -> Target:
    """hh → contacts → canonical; the group's contacts are shown separately."""
    ordered = sorted(
        members,
        key=lambda v: (
            v.published_at is None,
            -(v.published_at.timestamp() if v.published_at else 0),
            v.id,
        ),
    )
    hh = [
        v
        for v in ordered
        if is_hh(v.url, sources[v.source_id].platform if v.source_id in sources else None)
    ]
    if hh:
        return _target(hh[0], sources[hh[0].source_id], "hh")
    with_contacts = [v for v in ordered if _contacts(v)]
    if with_contacts:
        with_contacts.sort(key=lambda v: (-len(_contacts(v)), v.id))
        return _target(with_contacts[0], sources[with_contacts[0].source_id], "contacts")
    canonical = next(
        (v for v in ordered if v.id == group.canonical_vacancy_id),
        ordered[0] if ordered else None,
    )
    if canonical is None:
        raise ValueError("позиция без вакансий")
    return _target(canonical, sources[canonical.source_id], "canonical")


def manual(members: list[Vacancy], sources: dict[str, Source], vacancy_id: int) -> Target | None:
    vacancy = next((v for v in members if v.id == vacancy_id), None)
    if vacancy is None:
        return None
    return _target(vacancy, sources[vacancy.source_id], "manual")


def group_contacts(members: list[Vacancy]) -> list[str]:
    out: list[str] = []
    for vacancy in members:
        for value in _contacts(vacancy):
            if value not in out:
                out.append(value)
    return out


def target_data(target: Target | None, contacts: list[str]) -> dict[str, Any] | None:
    if target is None:
        return None
    return {
        "vacancy_id": target.vacancy_id,
        "reason": target.reason,
        "title": target.title,
        "source_id": target.source_id,
        "source_name": target.source_name,
        "platform": target.platform,
        "url": target.url,
        "contacts": contacts,
    }
