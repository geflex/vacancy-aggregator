"""Opening stored vacancies again by their own links (spec 036 §4, 029 §4.4).

After a run has gone through the search, the vacancies selected by saved feed filter sets — and
the hidden ones with watched hiding reasons — are opened as «Обновить» does, each at most once per
the common recheck interval. An explicit archive page closes a vacancy at once; an uncertain miss
closes it after `archive_misses` in a row.
"""

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import SourceConfig
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    FetchOptions,
    GoneError,
    StoredVacancy,
    UnavailableError,
)
from vacancy_aggregator.db.models import Exclusion, Vacancy
from vacancy_aggregator.domain import hide_watch, recheck
from vacancy_aggregator.domain.run_lists import (
    NewVacancy,
    RunCounters,
    build_snapshot,
    save_progress,
)
from vacancy_aggregator.runs.checks import apply_gone, apply_item, apply_miss
from vacancy_aggregator.runs.common import ConnectorFactory
from vacancy_aggregator.runs.follow import Follower, one_vacancy_context, with_redirects
from vacancy_aggregator.vacancy import NormalizedVacancy

log = logging.getLogger(__name__)


@dataclass
class RecheckSelectedCounters:
    partially_fetched: int = 0
    hidden: int = 0
    sets: int = 0


@dataclass
class RecheckResult:
    """What the recheck did beyond the run's own counters: `run` is updated as it goes."""

    selected: RecheckSelectedCounters
    opened: int = 0
    closed: int = 0
    item_errors: int = 0  # db errors
    error: str | None = None  # the connector failed: the recheck stopped


class RunResultProto(RunCounters, Protocol):
    returned: int
    updated_items: list[NewVacancy]
    returned_items: list[NewVacancy]
    events: list[NewVacancy]


async def _select_partially_fetched(
    session: AsyncSession, source_id: str, limit: int, now: datetime
):
    return await session.scalars(
        select(Vacancy)
        .where(
            Vacancy.source_id == source_id,
            Vacancy.creation_method == "collected",
            ~exists().where(
                Exclusion.source_id == Vacancy.source_id,
                Exclusion.external_id == Vacancy.external_id,
            ),
            Vacancy.partially_fetched.is_(True),
            Vacancy.is_archived.is_(False),
            Vacancy.checked_at.is_(None) | (Vacancy.checked_at < now),
        )
        .order_by(Vacancy.checked_at.asc().nulls_first(), Vacancy.id)
        .limit(limit)
    )


async def _get_vacancies(
    sessionmaker: async_sessionmaker[AsyncSession],
    source: SourceConfig,
    settings: Settings,
    now: datetime,
) -> tuple[RecheckSelectedCounters, list[tuple[int, StoredVacancy]]]:
    interval = settings.recheck_interval()
    limit = settings.max_items_for(source, first_run=False)
    async with sessionmaker() as session:
        partially_parsed = await _select_partially_fetched(session, source.id, limit=limit, now=now)
        hidden = await hide_watch.due_hidden(
            session,
            source.id,
            settings.hiding,
            now=now,
            max_age=settings.max_age_for(source),
            interval=interval,
            limit=limit,
        )
        selected = await recheck.due_by_sets(
            session,
            source.id,
            settings,
            now=now,
            interval=interval,
            limit=limit,
        )

    seen: set[int] = set()
    stored: list[tuple[int, StoredVacancy]] = []

    def extend_stored(vacancies: list[Vacancy]):
        count = 0
        for vacancy in vacancies:
            if len(stored) >= limit:
                break
            if vacancy.id in seen:
                continue
            seen.add(vacancy.id)
            stored.append(
                (
                    vacancy.id,
                    StoredVacancy(vacancy.external_id, vacancy.url, vacancy.title, vacancy.raw),
                )
            )
            count += 1
        return count

    counters = RecheckSelectedCounters()
    counters.partially_fetched = extend_stored(partially_parsed)
    counters.hidden = extend_stored(hidden)
    counters.sets = extend_stored(selected)

    return counters, stored


async def recheck_vacancies(
    source: SourceConfig,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    connector_factory: ConnectorFactory,
    options: FetchOptions,
    *,
    run_id: int,
    now: datetime,
    run: RunResultProto,  # TODO: remove this arg and protocol, return attrs in the result instead
    follower: Follower | None = None,
) -> RecheckResult:
    """Open the selected vacancies; the run's counters and lists grow inside each transaction
    (spec 040 §3.1)."""
    selected_counters, stored = await _get_vacancies(sessionmaker, source, settings, now)
    result = RecheckResult(selected=selected_counters)
    if not stored:
        return result
    platforms = list(getattr(source, "follow_links", []))
    if follower is None and platforms:
        follower = Follower(
            settings, env, sessionmaker, connector_factory, log, options, source=source
        )
    connector: Connector = connector_factory(source.platform)
    ctx = one_vacancy_context(source, settings, env, options)

    async def _fetch_one(stored_item_: StoredVacancy, follower_: Follower | None):
        item = await connector.fetch_one(ctx, stored_item_)
        if item is not None and follower_ is not None and platforms:  # spec 005
            target, redirects = await follower_.find(item, platforms)
            if target is not None:
                item = await follower_.follow(item, target, 0)
            elif redirects:
                item = with_redirects(item, redirects)
        return item

    async def _save_progress(vacancy_id_: int, item_: NormalizedVacancy | None, error: str | None):
        async with sessionmaker.begin() as session:
            db_vacancy = await session.get(Vacancy, vacancy_id_)
            if db_vacancy is None:  # deleted meanwhile
                return
            if item_ is None:
                db_vacancy.error = error
                checked = await apply_miss(
                    session,
                    db_vacancy,
                    source,
                    settings,
                    run_id=run_id,
                    now=datetime.now(UTC),
                )
                result.closed += int(checked.closed)
                return
            checked = await apply_item(
                session,
                db_vacancy,
                item_,
                source,
                settings,
                run_id=run_id,
                now=datetime.now(UTC),
            )
            run.updated += int(checked.updated)
            result.closed += int(checked.closed)
            run.returned += int(checked.returned)
            events = []
            if checked.updated or checked.returned:
                metadata = {**item_.metadata, **(checked.extracted or {})}
                event = build_snapshot(
                    vacancy_id_,
                    item_.title,
                    url=item_.url,
                    company=metadata.get("company"),
                    metadata=metadata,
                    published_at=item_.published_at,
                    first_seen_at=db_vacancy.first_seen_at,
                    changed_at=datetime.now(UTC),
                    is_updated=checked.updated,
                    is_returned=checked.returned,
                )
                if checked.updated:
                    run.updated_items.append(event)
                if checked.returned:
                    run.returned_items.append(event)
                run.events.append(event)
                events.append(event)
            await save_progress(session, run_id, run, events)

    async def _apply_gone(vacancy_id_: int):
        try:
            async with sessionmaker.begin() as session:
                db_vacancy = await session.get(Vacancy, vacancy_id_)
                if db_vacancy is None:  # deleted meanwhile
                    return
                checked = await apply_gone(session, db_vacancy, run_id, datetime.now(UTC))
                result.closed += int(checked.closed)
        except Exception:
            result.item_errors += 1
            log.exception("source %s: failed to close vacancy %s", source.id, vacancy_id)

    try:
        for n, (vacancy_id, stored_item) in enumerate(stored):
            if n:
                await asyncio.sleep(random.uniform(*settings.request_delay_for(source)))
            error = None
            try:
                item = await _fetch_one(stored_item, follower)
                result.opened += 1
            except UnavailableError as exc:
                # Hidden from search on the platform (a 403 page, not a captcha): for us it is
                # gone for now — an uncertain miss (spec 036 §5.3).
                result.opened += 1
                item, error = None, str(exc)
            except GoneError:
                result.opened += 1
                await _apply_gone(vacancy_id)
                continue
            except ConnectorError as exc:  # blocked or the site changed: don't keep knocking
                await options.save_error(exc, stored_item.url)
                result.error = str(exc)
                break
            except Exception as exc:
                await options.save_error(exc, stored_item.url)
                raise
            try:
                await _save_progress(vacancy_id, item, error)
            except Exception:
                result.item_errors += 1
                log.exception("source %s: failed to recheck vacancy %s", source.id, vacancy_id)
    finally:
        await connector.close()
    return result
