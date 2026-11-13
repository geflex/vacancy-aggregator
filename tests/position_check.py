"""A test-only guard that positions are kept in step with their vacancies (spec 027 §2.3).

On every flush it remembers the positions whose metadata depends on what changed (the logic of
the former `db.models` flush hooks) and the company spellings involved. On commit — and at the
end of a test for the rolled-back `session` fixture — it checks the result: the stored merged
metadata of each such position equals a fresh merge of its vacancies, and every spelling is in
the company registry. A writer that forgot `position_sync.touch` / `apply` fails here.
"""

from typing import Any

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from vacancy_aggregator.companies.registry import _norms_sync
from vacancy_aggregator.db.models import CompanyName, Vacancy, VacancyGroup
from vacancy_aggregator.domain import merge as merging
from vacancy_aggregator.domain.position_sync import company_of

_MERGED_VACANCY_ATTRS = ("source_metadata", "manual_metadata", "metadata_origin", "link_pending")
_MERGED_GROUP_ATTRS = ("resolutions", "canonical_vacancy_id")
_KEY = "position_check"


class _Seen:
    def __init__(self) -> None:
        self.groups: set[Any] = set()  # ids or VacancyGroup objects (new ones get ids on flush)
        self.vacancies: list[Vacancy] = []
        self.companies: list[Any] = []


def _seen(session: Session) -> _Seen:
    seen: _Seen = session.info.setdefault(_KEY, _Seen())
    return seen


def _before_flush(session: Session, _context: Any, _instances: Any) -> None:
    seen = _seen(session)
    for obj in session.new:
        if isinstance(obj, Vacancy):
            seen.vacancies.append(obj)
            seen.companies.append(company_of(obj))
    for obj in session.dirty:
        state = inspect(obj)
        if isinstance(obj, Vacancy):
            if any(state.attrs[a].history.has_changes() for a in _MERGED_VACANCY_ATTRS):
                seen.vacancies.append(obj)
                seen.companies.append(company_of(obj))
            for attr in ("group_id", "group"):
                added, _, deleted = state.attrs[attr].history
                seen.groups.update(v for v in [*(added or ()), *(deleted or ())] if v is not None)
        elif isinstance(obj, VacancyGroup) and any(
            state.attrs[a].history.has_changes() for a in _MERGED_GROUP_ATTRS
        ):
            seen.groups.add(obj)
    for obj in session.deleted:
        if isinstance(obj, Vacancy) and obj.group_id is not None:
            seen.groups.add(obj.group_id)


def verify(session: Session) -> None:
    """Fail if a touched position is stale or a company spelling is missing from the registry."""
    session.flush()
    seen: _Seen | None = session.info.pop(_KEY, None)
    if seen is None:
        return
    ids: set[int] = set()
    for g in seen.groups:
        gid = g.id if isinstance(g, VacancyGroup) else g
        if isinstance(gid, int):
            ids.add(gid)
    for vacancy in seen.vacancies:
        state = inspect(vacancy)
        if not (state.deleted or state.was_deleted or state.transient or state.detached):
            ids.add(vacancy.group_id)
    with session.no_autoflush:
        for gid in sorted(ids):
            group = session.get(VacancyGroup, gid)
            if group is None:
                continue
            members = session.scalars(
                select(Vacancy).where(Vacancy.group_id == gid).order_by(Vacancy.id)
            ).all()
            merged = merging.merge(
                [merging.member_of(v) for v in members],
                group.canonical_vacancy_id,
                group.resolutions or {},
            )
            assert (group.merged, group.confirmed_metadata, list(group.conflicts or [])) == (
                merged.metadata,
                merged.confirmed,
                merged.conflicts,
            ), (
                f"position {gid} is stale: a writer forgot position_sync.touch/apply\n"
                f"stored: {(group.merged, group.confirmed_metadata, group.conflicts)}\n"
                f"fresh:  {(merged.metadata, merged.confirmed, merged.conflicts)}"
            )
            seen.companies.append(merged.metadata.get("company"))
        raws = [c.strip() for c in seen.companies if isinstance(c, str) and c.strip()]
        norms = {n for _, n in _norms_sync(session, list(dict.fromkeys(raws)))}
        if norms:
            known = set(
                session.scalars(select(CompanyName.norm).where(CompanyName.norm.in_(norms)))
            )
            assert norms <= known, f"companies missing from the registry: {norms - known}"


def _before_commit(session: Session) -> None:
    verify(session)  # it flushes first: the commit's own flush comes after this event


def _after_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)


def install() -> None:
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "before_commit", _before_commit)
    event.listen(Session, "after_soft_rollback", lambda s, _t: _after_rollback(s))
