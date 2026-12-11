"""Automatic linking of obvious duplicates, left unconfirmed (spec 004 §3).

Works on the stored similar pairs (`similarity.search.store_similar`), so neither a new
vacancy nor a pass over the whole database after a settings change computes similarity.
"""

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import Text, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from vacancy_aggregator.companies.registry import company_id_of, vacancy_norm
from vacancy_aggregator.config.models import DedupSettings
from vacancy_aggregator.db.models import DedupState, LinkRejection, Vacancy, VacancySimilarity
from vacancy_aggregator.domain import groups, position_sync
from vacancy_aggregator.similarity.search import stale_condition, store_similar

log = logging.getLogger(__name__)

_STATE_ID = 1
RECOMPUTE_BATCH = 20


def _company(vacancy: type[Vacancy]) -> Any:
    """The vacancy's company of the registry (spec 021 §4.1): `Водород` and `ЗАО Водород` are
    one; a spelling not in the registry yet — by itself; '' — no company."""
    norm = vacancy_norm(vacancy)
    return func.coalesce(cast(company_id_of(norm), Text), norm, "")


def _has_description(vacancy: type[Vacancy]) -> Any:
    return func.btrim(vacancy.effective_description) != ""


def is_alone(vacancy: type[Vacancy]) -> Any:
    """Its position has no other vacancies: "not in a group" of spec 004 (006 §2)."""
    member = aliased(Vacancy)
    return ~exists(
        select(member.id).where(member.group_id == vacancy.group_id, member.id != vacancy.id)
    )


def _candidates(vacancy_ids: Any, threshold: float, same_company_only: bool) -> Any:
    """(vacancy, other, score) pairs that may be auto-linked, best first; `vacancy_ids` is a
    column/scalar the source vacancy is filtered by."""
    own, other, member = aliased(Vacancy), aliased(Vacancy), aliased(Vacancy)
    pair = VacancySimilarity
    # Rejected with the other vacancy or with anyone of its group.
    rejected = exists(
        select(LinkRejection.other_id)
        .join(member, member.id == LinkRejection.other_id)
        .where(
            LinkRejection.vacancy_id == own.id,
            member.group_id == other.group_id,
        )
    )
    stmt = (
        select(own.id.label("vacancy_id"), other.id.label("other_id"), pair.score)
        .select_from(pair)
        .join(own, own.id == pair.vacancy_id)
        .join(other, other.id == pair.other_id)
        .where(
            vacancy_ids(own),
            is_alone(own),
            pair.score >= threshold,
            _has_description(own),
            _has_description(other),
            ~rejected,
        )
        .order_by(pair.score.desc(), other.first_seen_at, other.id)
    )
    if same_company_only:
        stmt = stmt.where(
            or_(_company(own) == "", _company(other) == "", _company(own) == _company(other))
        )
    return stmt


async def auto_link(session: AsyncSession, vacancy_id: int, dedup: DedupSettings) -> bool:
    """Link a vacancy that is not in a group to its best match, unconfirmed (spec 004 §3.2)."""
    if dedup.auto_link_threshold is None:
        return False
    stmt = _candidates(
        lambda own: own.id == vacancy_id,
        dedup.auto_link_threshold,
        dedup.auto_link_same_company_only,
    )
    for row in (await session.execute(stmt)).all():
        vacancy = await session.get_one(Vacancy, vacancy_id, with_for_update=True)
        other = await session.get_one(Vacancy, row.other_id, with_for_update=True)
        if not await groups.is_alone(session, vacancy):
            return False
        other_alone = await groups.is_alone(session, other)
        # The earlier found one is canonical of a new pair; an existing group stays as it is.
        if other_alone and vacancy.first_seen_at < other.first_seen_at:
            current, attached = vacancy, other
        else:
            current, attached = other, vacancy
        if await groups.has_application(session, vacancy) and await groups.has_application(
            session, other
        ):
            continue  # a group has one application: try the next one
        vacancy.pre_link = groups.own_shared(await groups.position(session, vacancy))
        if other_alone:
            other.pre_link = groups.own_shared(await groups.position(session, other))
        await groups.link(session, current.id, attached.id, manual=False)
        vacancy.link_pending, vacancy.link_score = True, float(row.score)
        position_sync.touch(session, vacancy)
        await position_sync.apply(session)
        return True
    return False


class SettingsChanged(Exception):
    """The settings changed during a pass: it is rolled back and started over with the new ones."""


Changed = Callable[[], bool]


def _check(changed: Changed | None) -> None:
    if changed is not None and changed():
        raise SettingsChanged


async def _drop_unqualified(
    session: AsyncSession, dedup: DedupSettings, changed: Changed | None = None
) -> int:
    """Unconfirmed links the settings no longer allow are removed, not remembered (§3.5)."""
    pending = list(await session.scalars(select(Vacancy).where(Vacancy.link_pending)))
    dropped = 0
    for vacancy in pending:
        _check(changed)
        drop = dedup.auto_link_threshold is None or (vacancy.link_score or 0) < (
            dedup.auto_link_threshold - 1e-6
        )
        if not drop and dedup.auto_link_same_company_only:
            mine = await session.scalar(select(_company(Vacancy)).where(Vacancy.id == vacancy.id))
            others = await session.scalars(
                select(_company(Vacancy)).where(
                    Vacancy.group_id == vacancy.group_id, Vacancy.id != vacancy.id
                )
            )
            drop = bool(mine) and any(c and c != mine for c in others)
        if drop:
            await groups.unlink(session, vacancy.id, remember=False)
            dropped += 1
    return dropped


async def state_matches(session: AsyncSession, dedup: DedupSettings) -> bool:
    state = await session.get(DedupState, _STATE_ID)
    if state is None or state.same_company_only != dedup.auto_link_same_company_only:
        return False
    applied, wanted = state.auto_link_threshold, dedup.auto_link_threshold
    if applied is None or wanted is None:
        return applied is wanted
    return abs(applied - wanted) < 1e-6  # REAL keeps ~7 digits


async def apply_settings(
    session: AsyncSession, dedup: DedupSettings, changed: Changed | None = None
) -> int:
    """A pass over the whole database with the current settings; returns how many got linked.

    Vacancies not in a group are tried from the newest: a new duplicate joins the older one.
    `changed()` is checked on every vacancy: once true, `SettingsChanged` is raised, so the
    caller's transaction rolls the pass back instead of committing it with outdated settings.
    """
    await _drop_unqualified(session, dedup, changed)
    linked = 0
    if dedup.auto_link_threshold is not None:
        ids = (
            select(VacancySimilarity.vacancy_id)
            .where(VacancySimilarity.score >= dedup.auto_link_threshold)
            .distinct()
            .subquery()
        )
        todo = await session.scalars(
            select(Vacancy.id)
            .join(ids, ids.c.vacancy_id == Vacancy.id)
            .where(is_alone(Vacancy))
            .order_by(Vacancy.first_seen_at.desc(), Vacancy.id.desc())
        )
        for vacancy_id in list(todo):
            _check(changed)
            linked += await auto_link(session, vacancy_id, dedup)
    state = await session.get(DedupState, _STATE_ID)
    if state is None:
        state = DedupState(id=_STATE_ID, same_company_only=False)
        session.add(state)
    state.auto_link_threshold = dedup.auto_link_threshold
    state.same_company_only = dedup.auto_link_same_company_only
    state.applied_at = func.now()
    await session.flush()
    return linked


async def preview(session: AsyncSession, threshold: float, same_company_only: bool) -> int:
    """How many vacancies not in a group have a pair auto-linking would take (settings UI)."""
    stmt = _candidates(lambda own: own.id.is_not(None), threshold, same_company_only)
    sub = stmt.order_by(None).subquery()
    return await session.scalar(select(func.count(func.distinct(sub.c.vacancy_id)))) or 0


async def maintain(
    sessionmaker: async_sessionmaker[AsyncSession],
    dedup: DedupSettings | Callable[[], DedupSettings],
) -> tuple[int, int]:
    """Bring the stored data up to the settings (spec 004 §2, §3.5): recompute the pairs of stale
    vacancies in batches, then run the auto-linking pass if anything changed. Positions marked
    stale get their metadata recomputed first (spec 006).

    `dedup` may be a getter of the current settings (the worker's live config): they are checked
    before every batch and on every vacancy of the pass, and a change starts over with the new
    ones — the pass is rolled back, the pairs already recomputed are kept.

    Returns (recomputed, linked). Does nothing while another process holds the `dedup` lock.
    """
    current: Callable[[], DedupSettings] = dedup if callable(dedup) else (lambda: dedup)
    lock_key = func.hashtext("dedup")
    async with sessionmaker() as lock_session:
        conn = await lock_session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        if not await conn.scalar(select(func.pg_try_advisory_lock(lock_key))):
            return 0, 0
        try:
            await _refresh_positions(sessionmaker)
            recomputed = [0]  # survives restarts: pairs recomputed by an aborted attempt count
            while True:
                settings = current()

                def changed(settings: DedupSettings = settings) -> bool:
                    return current() != settings

                try:
                    await _recompute_stale(sessionmaker, settings, changed, recomputed)
                    async with sessionmaker.begin() as session:
                        linked = 0
                        if recomputed[0] or not await state_matches(session, settings):
                            linked = await apply_settings(session, settings, changed)
                    return recomputed[0], linked
                except SettingsChanged:
                    log.info("dedup settings changed during a pass, starting over")
        finally:
            await conn.scalar(select(func.pg_advisory_unlock(lock_key)))


async def _refresh_positions(sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    """Metadata of positions marked stale (after the migration, spec 006), in batches."""
    while True:
        async with sessionmaker.begin() as session:
            if not await groups.refresh_stale(session, RECOMPUTE_BATCH * 10):
                return


async def _recompute_stale(
    sessionmaker: async_sessionmaker[AsyncSession],
    dedup: DedupSettings,
    changed: Changed,
    recomputed: list[int],
) -> None:
    """Pairs of stale vacancies, a transaction per batch, counted into `recomputed[0]`; raises
    `SettingsChanged` between batches (committed ones stay valid for what they cover)."""
    while True:
        _check(changed)
        async with sessionmaker.begin() as session:
            ids = list(
                await session.scalars(
                    select(Vacancy.id)
                    .where(stale_condition(dedup))
                    .order_by(Vacancy.id)
                    .limit(RECOMPUTE_BATCH)
                )
            )
            for vacancy_id in ids:
                await store_similar(session, vacancy_id, dedup)
        if not ids:
            return
        recomputed[0] += len(ids)
