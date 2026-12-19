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
from vacancy_aggregator.db.models import Vacancy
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

log = logging.getLogger(__name__)


@dataclass
class RecheckResult:
    """What the recheck did beyond the run's own counters: `run` is updated as it goes."""

    opened: int = 0
    closed: int = 0
    item_errors: int = 0
    error: str | None = None  # the connector failed: the recheck stopped


class RunResultProto(RunCounters, Protocol):
    returned: int
    updated_items: list[NewVacancy]
    returned_items: list[NewVacancy]
    events: list[NewVacancy]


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
    result = RecheckResult()
    interval = settings.recheck_interval()
    limit = settings.max_items_for(source, first_run=False)
    async with sessionmaker() as session:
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
            limit=max(limit - len(hidden), 0),
        )
        seen: set[int] = set()
        stored: list[tuple[int, StoredVacancy]] = []
        for vacancy in [*hidden, *selected]:
            if vacancy.id in seen:
                continue
            seen.add(vacancy.id)
            stored.append(
                (
                    vacancy.id,
                    StoredVacancy(vacancy.external_id, vacancy.url, vacancy.title, vacancy.raw),
                )
            )
    if not stored:
        return result
    platforms = list(getattr(source, "follow_links", []))
    if follower is None and platforms:
        follower = Follower(
            settings, env, sessionmaker, connector_factory, log, options, source=source
        )
    connector: Connector = connector_factory(source.platform)
    ctx = one_vacancy_context(source, settings, env, options)
    try:
        for n, (vacancy_id, stored_item) in enumerate(stored):
            if n:
                await asyncio.sleep(random.uniform(*settings.request_delay_for(source)))
            try:
                item = await connector.fetch_one(ctx, stored_item)
                if item is not None and follower is not None and platforms:  # spec 005
                    target, redirects = await follower.find(item, platforms)
                    if target is not None:
                        item = await follower.follow(item, target, 0)
                    elif redirects:
                        item = with_redirects(item, redirects)
            except UnavailableError:
                # Hidden from search on the platform (a 403 page, not a captcha): for us it is
                # gone for now — an uncertain miss (spec 036 §5.3).
                item = None
            except GoneError:
                result.opened += 1
                try:
                    async with sessionmaker.begin() as session:
                        db_vacancy = await session.get(Vacancy, vacancy_id)
                        if db_vacancy is None:  # deleted meanwhile
                            continue
                        checked = await apply_gone(session, db_vacancy, run_id, datetime.now(UTC))
                        result.closed += int(checked.closed)
                except Exception:
                    result.item_errors += 1
                    log.exception("source %s: failed to close vacancy %s", source.id, vacancy_id)
                continue
            except ConnectorError as exc:  # blocked or the site changed: don't keep knocking
                result.error = str(exc)
                break
            result.opened += 1
            try:
                async with sessionmaker.begin() as session:
                    db_vacancy = await session.get(Vacancy, vacancy_id)
                    if db_vacancy is None:  # deleted meanwhile
                        continue
                    if item is None:
                        checked = await apply_miss(
                            session,
                            db_vacancy,
                            source,
                            settings,
                            run_id=run_id,
                            now=datetime.now(UTC),
                        )
                        result.closed += int(checked.closed)
                        continue
                    checked = await apply_item(
                        session,
                        db_vacancy,
                        item,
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
                        metadata = {**item.metadata, **(checked.extracted or {})}
                        event = build_snapshot(
                            vacancy_id,
                            item.title,
                            url=item.url,
                            company=metadata.get("company"),
                            metadata=metadata,
                            published_at=item.published_at,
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
            except Exception:
                result.item_errors += 1
                log.exception("source %s: failed to recheck vacancy %s", source.id, vacancy_id)
    finally:
        await connector.close()
    return result
