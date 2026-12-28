"""One run of one source (plan §4.2): connector -> exclusions -> keywords -> extract -> upsert."""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings, get_env
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    Connector,
    ConnectorError,
    FetchOptions,
    NormalizedVacancy,
    RunContext,
)
from vacancy_aggregator.db.models import Run, Source, Vacancy
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.deletion import discard_unmatched_cards, exclude_new
from vacancy_aggregator.domain.revisions import RevisionOrigin
from vacancy_aggregator.domain.run_lists import (
    NewVacancy,
    build_snapshot,
    save_progress,
)
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import excluded_ids, is_known, is_stored, upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.language import allowed as language_allowed
from vacancy_aggregator.matching.keywords import match_keywords
from vacancy_aggregator.runs.checks import apply_miss
from vacancy_aggregator.runs.common import ConnectorFactory
from vacancy_aggregator.runs.follow import Follower, keyword_text
from vacancy_aggregator.runs.locks import LockBusy, hold, source_key
from vacancy_aggregator.runs.recheck import recheck_vacancies
from vacancy_aggregator.runs.stall import StallGuard, stalled_error

log = logging.getLogger(__name__)

BATCH_SIZE = 20


class RunInProgress(Exception):
    """Another run of this source holds the lock."""


@dataclass
class RunResult:
    run_id: int
    source_id: str
    source_name: str
    trigger: str
    status: Literal["running", "failed", "partial", "success", "busy"] = "running"
    fetched: int = 0
    partially_fetched: int = 0
    matched: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    item_errors: int = 0  # db errors
    auto_linked: int = 0  # spec 004 §4a
    returned: int = 0  # hidden positions returned (spec 029 §4.3)
    # New ones not in an allowed language: hidden / excluded instead of stored (spec 030 §7, §8).
    hidden_language: int = 0
    deleted_language: int = 0
    error: str | None = None
    # The run's lists (spec 039 §4): snapshots in the order the run saw them.
    new: list[NewVacancy] = field(default_factory=list)
    updated_items: list[NewVacancy] = field(default_factory=list)
    returned_items: list[NewVacancy] = field(default_factory=list)
    # Every event once, in the order the run saw it (the lists above are by kind).
    events: list[NewVacancy] = field(default_factory=list)


def default_connector_factory(platform: str) -> Connector:
    from vacancy_aggregator.connectors.registry import get_connector

    return get_connector(platform)


def _text_of(item: NormalizedVacancy) -> str:
    return f"{item.title}\n{item.description_text or ''}"


async def _exclude_for_language(
    session: AsyncSession,
    settings: Settings,
    source_id: str,
    item: NormalizedVacancy,
    extracted: dict[str, Any],
) -> bool:
    """Mode `delete` (spec 030 §8): a new vacancy not in an allowed language goes to the
    exclusion list instead of the database; one stored already is never deleted. True if so."""
    language = settings.vacancy_language
    if language.mode != "delete" or language_allowed(extracted.get("language"), language.allowed):
        return False
    if await is_stored(session, source_id, item.external_id):
        return False
    company = {**extracted, **item.metadata}.get("company")
    await exclude_new(
        session,
        source_id,
        item.external_id,
        item.title,
        company if isinstance(company, str) else None,
        item.url,
        reason="language",
    )
    return True


async def _process_batch(
    session: AsyncSession,
    settings: Settings,
    source_id: str,
    keywords: list[str],
    exclude_keywords: list[str],
    since: datetime,
    batch: list[NormalizedVacancy],
    result: RunResult,
) -> None:
    excluded = await excluded_ids(session, source_id, (i.external_id for i in batch))
    result.skipped += sum(i.external_id in excluded for i in batch)
    candidates = [item for item in batch if item.external_id not in excluded]
    matches = await match_keywords(
        session, [keyword_text(i) for i in candidates], keywords, exclude_keywords
    )
    rejected = {
        item.external_id
        for item, match in zip(candidates, matches, strict=True)
        if not match.accepts_card(partial=item.partially_fetched)
        or (item.published_at is not None and item.published_at < since)
    }
    protected = await discard_unmatched_cards(
        session,
        source_id=source_id,
        external_ids={
            i.external_id for i in candidates if i.external_id in rejected and not i.is_archived
        },
    )
    events: list[NewVacancy] = []  # this batch's snapshots, fixed with the vacancies (spec 040 §3)
    for item in candidates:
        if item.external_id in rejected and item.external_id not in protected:
            continue
        result.matched += 1
        try:
            async with session.begin_nested():
                # The channel's own @username is not a recruiter contact.
                own = [u for u in [item.metadata.get("tg.channel")] if u]
                extracted = extract_metadata(
                    _text_of(item), ignore_usernames=own, language=settings.vacancy_language
                )
                if await _exclude_for_language(session, settings, source_id, item, extracted):
                    result.deleted_language += 1
                    continue
                upserted = await upsert_vacancy(
                    session,
                    source_id,
                    item,
                    extracted,
                    dedup=settings.dedup,
                    revision=RevisionOrigin(result.run_id, "collect"),
                    hiding=settings.hiding,
                    language=settings.vacancy_language,
                )
                if item.partially_fetched:
                    vacancy = await session.get_one(Vacancy, upserted.vacancy_id)
                    await apply_miss(
                        session,
                        vacancy,
                        settings.source(source_id),
                        settings,
                        run_id=result.run_id,
                        now=datetime.now(UTC),
                    )
        except Exception:
            result.item_errors += 1
            log.exception("source %s: failed to store item %s", source_id, item.external_id)
            continue
        result.auto_linked += upserted.auto_linked
        result.returned += upserted.returned
        if upserted.auto_hidden:
            # Not a new vacancy for the user: the number only (spec 030 §7).
            result.hidden_language += 1
        elif upserted.status == "created":
            result.created += 1
            metadata = {**extracted, **item.metadata}
            event = build_snapshot(
                upserted.vacancy_id,
                item.title,
                url=item.url,
                company=metadata.get("company"),
                metadata=metadata,
                published_at=item.published_at,
                first_seen_at=upserted.first_seen_at,
                changed_at=upserted.first_seen_at,
                auto_linked=upserted.auto_linked,
                is_new=True,
            )
            result.new.append(event)
            result.events.append(event)
            events.append(event)
        else:
            if upserted.status == "updated":
                result.updated += 1
            if upserted.status == "updated" or upserted.returned:
                metadata = {**extracted, **item.metadata}
                event = build_snapshot(
                    upserted.vacancy_id,
                    item.title,
                    url=item.url,
                    company=metadata.get("company"),
                    metadata=metadata,
                    published_at=item.published_at,
                    first_seen_at=upserted.first_seen_at,
                    changed_at=datetime.now(UTC),
                    is_updated=upserted.status == "updated",
                    is_returned=upserted.returned,
                )
                result.events.append(event)
                events.append(event)
                if event.is_updated:
                    result.updated_items.append(event)
                if event.is_returned:
                    result.returned_items.append(event)
    # Counters and lists in the same transaction as the batch (spec 040 §3.1).
    await save_progress(session, result.run_id, result, events)


async def run_source(
    source_id: str,
    settings: Settings,
    *,
    trigger: str = "cli",
    batch_id: uuid.UUID | None = None,
    run_id: int | None = None,
    options: FetchOptions = DEFAULT_OPTIONS,
    env: EnvSettings | None = None,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    connector_factory: ConnectorFactory = default_connector_factory,
) -> RunResult:
    """Run one source. `run_id` refers to an already queued run (from the API)."""
    env = env or get_env()
    sessionmaker = sessionmaker or get_sessionmaker()
    settings.source(source_id)  # KeyError for unknown sources
    batch_id = batch_id or uuid.uuid4()

    # Session-level advisory lock on an autocommit connection held for the whole run.
    try:
        async with hold(sessionmaker, source_key(source_id)):
            return await _run_locked(
                source_id,
                settings,
                env,
                sessionmaker,
                connector_factory,
                trigger=trigger,
                batch_id=batch_id,
                run_id=run_id,
                options=options,
            )
    except LockBusy:
        if run_id is not None:
            async with sessionmaker.begin() as session:
                await session.execute(delete(Run).where(Run.id == run_id))
        raise RunInProgress(source_id) from None


async def _run_locked(
    source_id: str,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    connector_factory: ConnectorFactory,
    *,
    trigger: str,
    batch_id: uuid.UUID,
    run_id: int | None,
    options: FetchOptions,
) -> RunResult:
    source = settings.source(source_id)
    now = datetime.now(UTC)
    async with sessionmaker.begin() as session:
        await sync_sources(session, settings)
        if run_id is None:
            run = Run(
                source_id=source_id,
                batch_id=batch_id,
                trigger=trigger,
                status="running",
                started_at=now,
                progress_at=now,
            )
            session.add(run)
        else:
            run = await session.get_one(Run, run_id)
            run.status, run.started_at, run.progress_at = "running", now, now
        await session.flush()
        run_id = run.id
        options = options.for_run(env, source_id, run_id, run.trigger)
        db_source = await session.get_one(Source, source_id)
        cursor = db_source.cursor

    result = RunResult(
        run_id=run_id,
        source_id=source_id,
        source_name=source.name or source_id,
        trigger=trigger,
    )
    guard = StallGuard(run_id, sessionmaker, settings.worker.stall_timeout_s)
    new_cursor: dict[str, Any] | None = None
    async with guard:
        keywords = settings.keywords_for(source)
        exclude_keywords = settings.exclude_keywords_for(source)
        since = now - settings.max_age_for(source)

        platforms = list(getattr(source, "follow_links", []))
        follower = (
            Follower(settings, env, sessionmaker, connector_factory, log, options, source=source)
            if platforms
            else None
        )
        seen: set[str] = set()

        async def store(batch: list[NormalizedVacancy]) -> None:
            if follower is not None:  # spec 005: before the keyword check, outside a transaction
                await follower.follow_batch(source_id, platforms, batch, since)
                seen.update(i.external_id for i in batch)
            async with sessionmaker.begin() as session:
                await _process_batch(
                    session, settings, source_id, keywords, exclude_keywords, since, batch, result
                )

        async with sessionmaker() as known_session:

            async def known(external_id: str) -> bool:
                return await is_known(known_session, source_id, external_id)

            ctx = RunContext(
                source=source,
                settings=settings,
                env=env,
                keywords=keywords,
                cursor=cursor,
                since=since,
                max_items=settings.max_items_for(source, first_run=cursor is None),
                known=known,
                log=logging.getLogger(f"vacancy_aggregator.source.{source_id}"),
                options=options,
                request_delay=settings.request_delay_for(source),
                block_resources=settings.block_resources_for(source),
            )
            connector: Connector | None = None
            batch: list[NormalizedVacancy] = []
            try:
                connector = connector_factory(source.platform)
                async for item in connector.fetch(ctx):
                    result.fetched += 1
                    if item.partially_fetched:
                        result.partially_fetched += 1
                    batch.append(item)
                    if len(batch) >= BATCH_SIZE:
                        await store(batch)
                        batch = []
            except ConnectorError as exc:
                await options.save_error(exc, getattr(source, "url", None))
                result.status, result.error = "failed", str(exc)
            except Exception as exc:
                await options.save_error(exc, getattr(source, "url", None))
                log.exception("source %s: run failed", source_id)
                result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"
            finally:
                if connector is not None:
                    await connector.close()
            # Items fetched before a connector error are stored too.
            if batch:
                try:
                    await store(batch)
                except Exception:
                    log.exception("source %s: failed to store the last batch", source_id)
                    result.item_errors += len(batch)
            # Links that failed to open on earlier runs (spec 005 §4).
            if follower is not None and result.status != "failed":
                try:
                    retries = [
                        await follower.follow(post, target, attempts)
                        for post, target, attempts in await follower.pending(source_id, seen)
                    ]
                    if retries:
                        async with sessionmaker.begin() as session:
                            await _process_batch(
                                session, settings, source_id, keywords, exclude_keywords, since,
                                retries, result,
                            )  # fmt: skip
                except Exception:
                    log.exception("source %s: retrying links failed", source_id)

        # Hidden vacancies with watched hiding reasons, opened again (spec 029 §4.4).
        recheck_error = None
        if result.status != "failed":
            try:
                rechecked = await recheck_vacancies(
                    source, settings, env, sessionmaker, connector_factory, options,
                    run_id=run_id, now=now, run=result, follower=follower,
                )  # fmt: skip
                log.info("source %s: selected for recheck %s", source_id, rechecked.selected)
                result.item_errors += rechecked.item_errors
                recheck_error = rechecked.error
            except Exception as exc:
                log.exception("source %s: rechecking vacancies failed", source_id)
                recheck_error = f"{type(exc).__name__}: {exc}"

        if result.status != "failed":
            problems = []
            if result.partially_fetched:
                problems.append(f"не удалось открыть {result.partially_fetched} карточек из ленты")
            if result.item_errors:
                problems.append(f"не удалось сохранить {result.item_errors} вакансий (см. лог)")
            if follower is not None and follower.errors:
                n = len(follower.errors)
                problems.append(
                    f"не удалось открыть ссылок на площадки: {n} ({follower.errors[0]})"
                )
            if recheck_error:
                problems.append(f"перепроверка вакансий прервана: {recheck_error}")
            result.status = "partial" if problems else "success"
            result.error = "; ".join(problems) or None
        new_cursor = ctx.new_cursor
    if guard.stalled:
        result.status = "failed"
        result.error = stalled_error(settings.worker.stall_timeout_s)

    finished = datetime.now(UTC)
    async with sessionmaker.begin() as session:
        run = await session.get_one(Run, run_id)
        run.status, run.finished_at, run.error = result.status, finished, result.error
        if guard.stalled:
            # Cancelled mid-way: what was saved stays, the counters in memory may be ahead
            # of the database (spec 040 §3.1, §5.3).
            run.interrupted_at = finished
        else:
            run.partially_fetched = result.partially_fetched
            run.fetched, run.matched, run.created = result.fetched, result.matched, result.created
            run.updated, run.skipped = result.updated, result.skipped
            run.hidden_language, run.deleted_language = (
                result.hidden_language,
                result.deleted_language,
            )
        db_source = await session.get_one(Source, source_id)
        db_source.last_run_at, db_source.last_run_status = finished, result.status
        # A failed run may have stopped half-way: keep the old cursor so nothing is skipped.
        if result.status != "failed" and new_cursor is not None:
            db_source.cursor = new_cursor
    return result
