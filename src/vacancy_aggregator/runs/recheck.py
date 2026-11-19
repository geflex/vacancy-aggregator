"""Opening hidden vacancies again to see the employer's edits (spec 029 §4.4).

After a run has gone through the search, its vacancies in hidden positions with watched hiding
reasons are opened by their own links, as «Обновить» does (001 §8.3): outside the edit window,
at most once per `recheck_interval`, archived ones too. A revision with a watched change returns
the position (§4.3).
"""

import asyncio
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import SourceConfig, parse_duration
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    FetchOptions,
    StoredVacancy,
    UnavailableError,
)
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain import hide_watch, revisions
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.runs.follow import Follower, one_vacancy_context, with_redirects

log = logging.getLogger(__name__)


@dataclass
class RecheckResult:
    opened: int = 0
    updated: int = 0
    closed: int = 0
    returned: int = 0
    item_errors: int = 0
    error: str | None = None  # the connector failed: the recheck stopped


async def recheck_hidden(
    source: SourceConfig,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    connector_factory: Callable[[str], Connector],
    options: FetchOptions,
    *,
    run_id: int,
    now: datetime,
    follower: Follower | None = None,
) -> RecheckResult:
    result = RecheckResult()
    interval = parse_duration(source.recheck_interval)
    async with sessionmaker() as session:
        due = await hide_watch.due_hidden(
            session,
            source.id,
            settings.hiding,
            now=now,
            max_age=settings.max_age_for(source),
            interval=interval,
            limit=settings.max_items_for(source, first_run=False),
        )
        stored = [(v.id, StoredVacancy(v.external_id, v.url, v.title, v.raw)) for v in due]
    if not stored:
        return result
    platforms = list(getattr(source, "follow_links", []))
    connector: Connector = connector_factory(source.platform)
    ctx = one_vacancy_context(source, settings, env, options)
    try:
        for n, (vacancy_id, vacancy) in enumerate(stored):
            if n:
                await asyncio.sleep(random.uniform(*settings.request_delay_for(source)))
            try:
                item = await connector.fetch_one(ctx, vacancy)
                if item is not None and follower is not None and platforms:  # spec 005
                    target, redirects = await follower.find(item, platforms)
                    if target is not None:
                        item = await follower.follow(item, target, 0)
                    elif redirects:
                        item = with_redirects(item, redirects)
            except UnavailableError:
                # Hidden from search on the platform (a 403 page, not a captcha): for us it is
                # gone, like a vacancy that is no more — keep rechecking the rest.
                item = None
            except ConnectorError as exc:  # blocked or the site changed: don't keep knocking
                result.error = str(exc)
                break
            result.opened += 1
            try:
                async with sessionmaker.begin() as session:
                    stored_vacancy = await session.get(Vacancy, vacancy_id)
                    if stored_vacancy is None:  # deleted meanwhile
                        continue
                    if item is None:
                        await revisions.record_closed(
                            session, stored_vacancy, run_id, datetime.now(UTC)
                        )
                        result.closed += int(not stored_vacancy.is_archived)
                        stored_vacancy.is_archived = True
                        continue
                    item.external_id = stored_vacancy.external_id
                    own = [u for u in [item.metadata.get("tg.channel")] if u]
                    text = f"{item.title}\n{item.description_text or ''}"
                    upserted = await upsert_vacancy(
                        session,
                        source.id,
                        item,
                        extract_metadata(text, ignore_usernames=own),
                        dedup=settings.dedup,
                        revision=revisions.RevisionOrigin(run_id, "collect"),
                        hiding=settings.hiding,
                    )
                    result.updated += int(upserted.status == "updated")
                    result.returned += int(upserted.returned)
            except Exception:
                result.item_errors += 1
                log.exception("source %s: failed to recheck vacancy %s", source.id, vacancy_id)
    finally:
        await connector.close()
    return result
