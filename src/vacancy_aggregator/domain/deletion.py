"""Manual deletion and the exclusion list (spec §5.4)."""

from collections.abc import Sequence

from sqlalchemy import ColumnElement, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.config.models import MANUAL_SOURCE_ID
from vacancy_aggregator.db.models import (
    Application,
    ChatThread,
    CoverLetterDraft,
    CvAdaptation,
    CvDocument,
    CvVariant,
    Exclusion,
    FeedReviewItem,
    FeedReviewMark,
    InterviewSession,
    LinkRejection,
    LlmGeneration,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.db.session import rowcount
from vacancy_aggregator.domain.applications import Released
from vacancy_aggregator.domain.groups import repair_groups


async def _handover(session: AsyncSession, ids: Sequence[int]) -> dict[int, int | None]:
    """Where each application of the deleted vacancies goes: application id -> surviving member.

    A group's application survives its vacancy while the group has other members (spec 002 §3
    p.8): it moves to the canonical one, else to the member with the smallest id — one without
    an application of its own. `None`: the application is deleted with the vacancy.
    """
    owned = (
        await session.execute(
            select(Application.id, Vacancy.group_id, VacancyGroup.canonical_vacancy_id)
            .join(Vacancy, Vacancy.id == Application.vacancy_id)
            .outerjoin(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
            .where(Application.vacancy_id.in_(ids))
        )
    ).all()
    group_ids = {r.group_id for r in owned if r.group_id is not None}
    candidates: dict[int, list[int]] = {}
    if group_ids:
        applied = select(Application.id).where(Application.vacancy_id == Vacancy.id).exists()
        for vacancy_id, group_id in await session.execute(
            select(Vacancy.id, Vacancy.group_id)
            .where(Vacancy.group_id.in_(group_ids), Vacancy.id.not_in(ids), ~applied)
            .order_by(Vacancy.id)
        ):
            candidates.setdefault(group_id, []).append(vacancy_id)
    targets: dict[int, int | None] = {}
    for r in owned:
        free = candidates.get(r.group_id, [])
        canonical = r.canonical_vacancy_id
        target = canonical if canonical in free else next(iter(free), None)
        if target is not None:
            free.remove(target)
        targets[r.id] = target
    return targets


async def released_by(session: AsyncSession, ids: Sequence[int]) -> Released:
    """What the applications deleted along with the vacancies (not handed over) let go of."""
    lost = [a for a, target in (await _handover(session, ids)).items() if target is None]
    released = Released()
    if lost:
        for application in await session.scalars(
            select(Application).where(Application.id.in_(lost))
        ):
            released.add(application)
    return released


async def delete_vacancies(
    session: AsyncSession, ids: Sequence[int], *, exclude: bool = True
) -> int:
    """Delete vacancies for good, leaving exclusion records so collectors skip them.

    Manual vacancies (spec §5.5) are never collected, so they leave no exclusion record; with
    `exclude=False` no vacancy does ("не исключать", spec §5.4).
    """
    if not ids:
        return 0
    rows = (
        await session.execute(
            select(
                Vacancy.id,
                Vacancy.source_id,
                Vacancy.external_id,
                Vacancy.effective_title.label("title"),
                Vacancy.effective_metadata["company"].astext.label("company"),
                Vacancy.url,
                Vacancy.group_id,
            ).where(Vacancy.id.in_(ids))
        )
    ).all()
    if not rows:
        return 0
    keys = ("source_id", "external_id", "title", "company", "url")
    excluded = [
        {k: r._mapping[k] for k in keys}
        for r in rows
        if exclude and r.source_id != MANUAL_SOURCE_ID
    ]
    if excluded:
        await session.execute(
            insert(Exclusion)
            .values(excluded)
            .on_conflict_do_nothing(index_elements=[Exclusion.source_id, Exclusion.external_id])
        )
    for application_id, target in (await _handover(session, ids)).items():
        if target is not None:
            await session.execute(
                update(Application)
                .where(Application.id == application_id)
                .values(vacancy_id=target)
            )
    groups = {r.group_id for r in rows if r.group_id is not None}
    await session.execute(delete(Vacancy).where(Vacancy.id.in_([r.id for r in rows])))
    await session.flush()
    await repair_groups(session, groups)
    return len(rows)


async def _has_user_data(session: AsyncSession, *, vacancy: Vacancy, group: VacancyGroup) -> bool:
    if (
        vacancy.manual_metadata
        or vacancy.filled_previous
        or group.notes
        or group.priority
        or group.hidden
        or group.resolutions
        or group.returned_at
    ):
        return True

    # Deleting a card can cascade to user data or detach it from the vacancy.
    references = (
        Application.vacancy_id,
        ChatThread.vacancy_id,
        ChatThread.context_vacancy_id,
        CoverLetterDraft.vacancy_id,
        CvVariant.vacancy_id,
        CvDocument.vacancy_id,
        CvAdaptation.vacancy_id,
        InterviewSession.vacancy_id,
        LlmGeneration.vacancy_id,
        LinkRejection.vacancy_id,
        LinkRejection.other_id,
        FeedReviewItem.target_vacancy_id,
    )
    used = or_(
        exists().where(Vacancy.group_id == group.id, Vacancy.id != vacancy.id),
        exists().where(FeedReviewItem.position_id == group.id),
        exists().where(FeedReviewMark.position_id == group.id),
        *(exists().where(column == vacancy.id) for column in references),
    )
    return bool(await session.scalar(select(used)))


async def discard_unmatched_cards(
    session: AsyncSession, *, source_id: str, external_ids: set[str]
) -> set[str]:
    """Delete only untouched partials. Return protected IDs that should still get details."""
    if not external_ids:
        return set()
    rows = await session.execute(
        select(Vacancy, VacancyGroup)
        .join(VacancyGroup, VacancyGroup.id == Vacancy.group_id)
        .where(
            Vacancy.source_id == source_id,
            Vacancy.external_id.in_(external_ids),
            Vacancy.partially_fetched.is_(True),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    keep = set()
    discard = []
    for vacancy, group in rows:
        if await _has_user_data(session, vacancy=vacancy, group=group):
            keep.add(vacancy.external_id)
        else:
            discard.append(vacancy.id)
    await delete_vacancies(session, discard, exclude=False)
    return keep


async def remove_exclusions(session: AsyncSession, ids: Sequence[int]) -> int:
    """The vacancy may be collected again on the next run if it is still on the platform."""
    if not ids:
        return 0
    result = await session.execute(delete(Exclusion).where(Exclusion.id.in_(ids)))
    return rowcount(result)


async def exclusions(
    session: AsyncSession,
    q: str | None,
    source_id: str | None,
    offset: int,
    limit: int,
    reason: str | None = None,
) -> tuple[list[Exclusion], int]:
    """A page of the exclusion list, newest first, and the total (spec §5.4); `reason` —
    deleted by the user or for the language (spec 030 §8)."""
    conditions: list[ColumnElement[bool]] = []
    if q:
        conditions.append(Exclusion.title.ilike(f"%{q}%") | Exclusion.company.ilike(f"%{q}%"))
    if source_id:
        conditions.append(Exclusion.source_id == source_id)
    if reason:
        conditions.append(Exclusion.reason == reason)
    total = await session.scalar(select(func.count(Exclusion.id)).where(*conditions)) or 0
    rows = await session.scalars(
        select(Exclusion)
        .where(*conditions)
        .order_by(Exclusion.deleted_at.desc(), Exclusion.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(rows), total


async def exclude_new(
    session: AsyncSession,
    source_id: str,
    external_id: str,
    title: str,
    company: str | None,
    url: str | None,
    reason: str,
) -> bool:
    """Exclude a vacancy that is not stored (spec 030 §8): the next runs skip it like a deleted
    one. False if it was excluded already."""
    result = await session.execute(
        insert(Exclusion)
        .values(
            source_id=source_id,
            external_id=external_id,
            title=title,
            company=company,
            url=url,
            reason=reason,
        )
        .on_conflict_do_nothing(index_elements=[Exclusion.source_id, Exclusion.external_id])
    )
    return rowcount(result) > 0
