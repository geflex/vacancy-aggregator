"""One run of one source (plan §4.2): connector -> exclusions -> keywords -> extract -> upsert."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.companies import registry
from vacancy_aggregator.config import EnvSettings, Settings, get_env, parse_window
from vacancy_aggregator.config.models import WebSource, parse_duration
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    Connector,
    ConnectorError,
    FetchOptions,
    NormalizedVacancy,
    RunContext,
    Visit,
)
from vacancy_aggregator.db.models import Run, Source
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.deletion import exclude_new
from vacancy_aggregator.domain.revisions import RevisionOrigin, visit
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.domain.vacancies import excluded_ids, is_known, is_stored, upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.language import allowed as language_allowed
from vacancy_aggregator.matching.keywords import match_keywords
from vacancy_aggregator.runs.follow import Follower, keyword_text
from vacancy_aggregator.runs.recheck import recheck_hidden

log = logging.getLogger(__name__)

BATCH_SIZE = 20


class RunInProgress(Exception):
    """Another run of this source holds the lock."""


@dataclass(frozen=True)
class NewVacancy:
    id: int
    title: str
    company: str | None
    salary: str | None
    url: str | None


@dataclass
class RunResult:
    run_id: int
    source_id: str
    source_name: str
    trigger: str
    status: str = "running"
    fetched: int = 0
    matched: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    item_errors: int = 0
    auto_linked: int = 0  # spec 004 §4a
    returned: int = 0  # hidden positions returned (spec 029 §4.3)
    # New ones not in an allowed language: hidden / excluded instead of stored (spec 030 §7, §8).
    hidden_language: int = 0
    deleted_language: int = 0
    error: str | None = None
    new: list[NewVacancy] = field(default_factory=list)


ConnectorFactory = Callable[[str], Connector]


def default_connector_factory(platform: str) -> Connector:
    from vacancy_aggregator.connectors.registry import get_connector

    return get_connector(platform)


def format_salary(metadata: dict[str, Any]) -> str | None:
    low, high = metadata.get("salary_from"), metadata.get("salary_to")
    if low is None and high is None:
        return None
    currency = metadata.get("salary_currency") or ""
    periods = {"hour": "/час", "year": "/год", "unit": " за единицу"}
    period = periods.get(metadata.get("salary_period") or "", "")
    if low is not None and high is not None and low != high:
        amount = f"{low:,}–{high:,}"
    elif low is not None:
        amount = f"от {low:,}" if high is None else f"{low:,}"
    else:
        amount = f"до {high:,}"
    return f"{amount} {currency}{period}".replace(",", " ").strip()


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
    # max_age holds for every connector, whatever its own paging does (spec §6).
    candidates = [
        i
        for i in batch
        if i.external_id not in excluded and (i.published_at is None or i.published_at >= since)
    ]
    matches = await match_keywords(
        session, [keyword_text(i) for i in candidates], keywords, exclude_keywords
    )
    for item, match in zip(candidates, matches, strict=True):
        if not match.accepted:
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
            company = metadata.get("company")
            if isinstance(company, str) and (
                ref := (await registry.refs_of(session, [company])).get(company)
            ):
                company = ref.name  # the canonical name (spec 021 §4.1)
            result.new.append(
                NewVacancy(
                    id=upserted.vacancy_id,
                    title=item.title,
                    company=company,
                    salary=format_salary(metadata),
                    url=item.url,
                )
            )
        elif upserted.status == "updated":
            result.updated += 1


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
    lock_key = func.hashtext(f"run:{source_id}")

    # Session-level advisory lock on an autocommit connection held for the whole run.
    async with sessionmaker() as lock_session:
        conn = await lock_session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        locked = await conn.scalar(select(func.pg_try_advisory_lock(lock_key)))
        if not locked:
            if run_id is not None:
                async with sessionmaker.begin() as session:
                    await session.execute(delete(Run).where(Run.id == run_id))
            raise RunInProgress(source_id)
        try:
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
        finally:
            await conn.scalar(select(func.pg_advisory_unlock(lock_key)))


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
            )
            session.add(run)
        else:
            run = await session.get_one(Run, run_id)
            run.status, run.started_at = "running", now
        await session.flush()
        run_id = run.id
        db_source = await session.get_one(Source, source_id)
        cursor = db_source.cursor

    result = RunResult(
        run_id=run_id, source_id=source_id, source_name=source.name or source_id, trigger=trigger
    )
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
    card_titles: dict[str, str] = {}  # the search titles of opened cards (spec 028 §3.6)

    async def store(batch: list[NormalizedVacancy]) -> None:
        for item in batch:
            title = card_titles.get(item.external_id)
            if item.inputs is not None and title is not None:
                item.inputs["card_title"] = title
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

        visit_fn = None
        if isinstance(source, WebSource):
            window = parse_window(source.edit_window)
            interval = parse_duration(source.recheck_interval)

            async def visit_fn(
                external_id: str, title: str | None, published_at: datetime | None
            ) -> Visit:
                result = await visit(
                    known_session, source_id, external_id, title, published_at,
                    window=window, interval=interval, now=now,
                )  # fmt: skip
                if title and result in (Visit.NEW, Visit.RECHECK):
                    card_titles[external_id] = title
                return result

        ctx = RunContext(
            source=source,
            settings=settings,
            env=env,
            keywords=keywords,
            cursor=cursor,
            since=since,
            max_items=settings.max_items_for(source, first_run=cursor is None),
            known=known,
            visit_fn=visit_fn,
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
                batch.append(item)
                if len(batch) >= BATCH_SIZE:
                    await store(batch)
                    batch = []
        except ConnectorError as exc:
            result.status, result.error = "failed", str(exc)
        except Exception as exc:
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
            rechecked = await recheck_hidden(
                source, settings, env, sessionmaker, connector_factory, options,
                run_id=run_id, now=now, follower=follower,
            )  # fmt: skip
            result.updated += rechecked.updated
            result.returned += rechecked.returned
            result.item_errors += rechecked.item_errors
            recheck_error = rechecked.error
        except Exception as exc:
            log.exception("source %s: rechecking hidden vacancies failed", source_id)
            recheck_error = f"{type(exc).__name__}: {exc}"

    if result.status != "failed":
        problems = []
        if result.item_errors:
            problems.append(f"не удалось сохранить {result.item_errors} вакансий (см. лог)")
        if follower is not None and follower.errors:
            n = len(follower.errors)
            problems.append(f"не удалось открыть ссылок на площадки: {n} ({follower.errors[0]})")
        if recheck_error:
            problems.append(f"перепроверка скрытых прервана: {recheck_error}")
        result.status = "partial" if problems else "success"
        result.error = "; ".join(problems) or None

    finished = datetime.now(UTC)
    async with sessionmaker.begin() as session:
        run = await session.get_one(Run, run_id)
        run.status, run.finished_at, run.error = result.status, finished, result.error
        run.fetched, run.matched, run.created = result.fetched, result.matched, result.created
        run.updated, run.skipped = result.updated, result.skipped
        run.hidden_language, run.deleted_language = result.hidden_language, result.deleted_language
        db_source = await session.get_one(Source, source_id)
        db_source.last_run_at, db_source.last_run_status = finished, result.status
        # A failed run may have stopped half-way: keep the old cursor so nothing is skipped.
        if result.status != "failed" and ctx.new_cursor is not None:
            db_source.cursor = ctx.new_cursor
    return result
