"""Refreshing one vacancy from its platform (spec §8.3).

A run of the source with one vacancy: queued by the API (`runs.vacancy_id`), executed by the
worker. Platform data is upserted by the merge rules (manual edits stay), no keyword filter, no
notification, and it does not move the source's schedule. A vacancy gone from the platform is
marked archived.
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import SourceConfig
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    Connector,
    ConnectorError,
    FetchOptions,
    GoneError,
    StoredVacancy,
    UnavailableError,
)
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.runs.by_link import add_by_link, refresh_link
from vacancy_aggregator.runs.checks import apply_gone, apply_item, apply_miss
from vacancy_aggregator.runs.common import ConnectorFactory
from vacancy_aggregator.runs.follow import Follower, one_vacancy_context, with_redirects
from vacancy_aggregator.runs.locks import hold, vacancy_key
from vacancy_aggregator.runs.pipeline import default_connector_factory
from vacancy_aggregator.runs.queue import CHANNEL
from vacancy_aggregator.runs.stall import StallGuard, mark_stalled, stalled_error
from vacancy_aggregator.vacancy import NormalizedVacancy

log = logging.getLogger(__name__)

TRIGGER = "refresh"


class RefreshError(ValueError):
    """The vacancy cannot be refreshed (manual, source not in settings.yaml)."""


async def enqueue_refresh(session: AsyncSession, vacancy: Vacancy, settings: Settings) -> Run:
    """Queue a refresh run (an active one for the same vacancy is reused).

    A vacancy added by a link (spec 023 §5) is loaded by its link again: the run carries it.
    """
    by_link = refresh_link(vacancy)
    if by_link is None:
        try:
            settings.source(vacancy.source_id)
        except KeyError:
            raise RefreshError("источника вакансии нет в settings.yaml") from None
    active = await session.scalar(
        select(Run.id).where(Run.vacancy_id == vacancy.id, Run.status.in_(("queued", "running")))
    )
    if active is not None:
        return await session.get_one(Run, active)
    run = Run(
        source_id=vacancy.source_id,
        batch_id=uuid.uuid4(),
        trigger=TRIGGER,
        status="queued",
        notify=False,
        vacancy_id=vacancy.id,
        link=by_link[0] if by_link else None,
        link_source=by_link[1] if by_link else None,
    )
    session.add(run)
    await session.flush()
    await session.execute(text(f"NOTIFY {CHANNEL}"))  # delivered on commit
    return run


async def refresh_vacancy(
    run_id: int,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    connector_factory: ConnectorFactory = default_connector_factory,
    options: FetchOptions = DEFAULT_OPTIONS,
) -> str:
    """Execute a queued one-vacancy run under its own lock (spec 040 §5.1)."""
    async with hold(sessionmaker, vacancy_key(run_id)):
        async with StallGuard(run_id, sessionmaker, settings.worker.stall_timeout_s) as guard:
            status = await _refresh_locked(
                run_id,
                settings,
                env,
                sessionmaker,
                connector_factory=connector_factory,
                options=options,
            )
        if guard.stalled:  # cancelled mid-way: the run is failed, what was saved stays
            await mark_stalled(sessionmaker, run_id, stalled_error(settings.worker.stall_timeout_s))
            return "failed"
        return status


async def _refresh_locked(
    run_id: int,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    connector_factory: ConnectorFactory = default_connector_factory,
    options: FetchOptions = DEFAULT_OPTIONS,
) -> str:
    status, error, fetched, updated = "success", None, 0, 0

    async def __set_running(session: AsyncSession):
        run = await session.get_one(Run, run_id)
        run.started_at = run.progress_at = datetime.now(UTC)
        run.status = "running"
        return run

    async def __fetch(connector: Connector, source_: SourceConfig, stored_: StoredVacancy):
        try:
            item_ = await connector.fetch_one(
                one_vacancy_context(source_, settings, env, options), stored_
            )
            return item_, False
        except UnavailableError:
            # Hidden from search on the platform: for us it is gone for now (spec 029 §4.4).
            return None, False
        except GoneError:
            # The platform definitively has no such vacancy (spec 036 §5.1).
            return None, True
        except Exception as exc:
            await options.save_error(exc, stored_.url)
            raise

    async def __maybe_follow_links(source_: SourceConfig, item_: NormalizedVacancy | None):
        follow_error: str | None = None
        # Spec 005: the post and the platform page it links to, opened again.
        platforms = list(getattr(source_, "follow_links", []))
        if item_ is not None and platforms:
            follower = Follower(
                settings, env, sessionmaker, connector_factory, log, options, source=source_
            )
            target, redirects = await follower.find(item_, platforms)
            if target is not None:
                item_ = await follower.follow(item_, target, 0)
            elif redirects:
                item_ = with_redirects(item_, redirects)
            follow_error = follower.errors[0] if follower.errors else None
        return item_, follow_error

    async def __save_item(
        source_: SourceConfig,
        run: Run,
        item_: NormalizedVacancy | None,
        gone_: bool,
        follow_error_: str | None,
    ):
        nonlocal status, error, fetched, updated

        async with sessionmaker.begin() as session:
            vacancy = await session.get_one(Vacancy, run.vacancy_id)
            if gone_:
                await apply_gone(session, vacancy, run_id, datetime.now(UTC))
                error = "вакансии больше нет на площадке — помечена архивной"
            elif item_ is None:
                checked = await apply_miss(
                    session,
                    vacancy,
                    source_,
                    settings,
                    run_id=run_id,
                    now=datetime.now(UTC),
                )
                if checked.closed:
                    error = "вакансии больше нет на площадке — помечена архивной"
                else:
                    error = (
                        f"вакансия недоступна ({checked.miss} из "
                        f"{settings.archive_misses_for(source_)})"
                    )
            else:
                fetched = 1
                checked = await apply_item(
                    session,
                    vacancy,
                    item_,
                    source_,
                    settings,
                    run_id=run_id,
                    now=datetime.now(UTC),
                    kind="refresh",
                )
                updated = int(checked.updated)
                if checked.discarded:
                    error = "вакансия не прошла фильтры источника и удалена"
                if follow_error_:
                    status = "partial"
                    error = f"не удалось открыть ссылку на площадку: {follow_error_}"

    async with sessionmaker() as session:
        link = await session.scalar(select(Run.link).where(Run.id == run_id))
    if link is not None:  # adding by a link, or refreshing a vacancy added so (spec 023)
        return await add_by_link(
            run_id, settings, env, sessionmaker, connector_factory=connector_factory,
            options=options,
        )  # fmt: skip

    async with sessionmaker.begin() as session:
        run = await __set_running(session)
        options = options.for_run(env, run.source_id, run_id, run.trigger)
        vacancy = await session.get(Vacancy, run.vacancy_id) if run.vacancy_id else None
        stored = (
            StoredVacancy(vacancy.external_id, vacancy.url, vacancy.title, vacancy.raw)
            if vacancy
            else None
        )

    try:
        if stored is None:
            raise ConnectorError("вакансия удалена")
        source = settings.source(run.source_id)
        connector = connector_factory(source.platform)
        try:
            item, gone = await __fetch(connector, source, stored)
        finally:
            await connector.close()
        item, follow_error = await __maybe_follow_links(source, item)
        await __save_item(source, run, item, gone, follow_error)
    except (ConnectorError, KeyError) as exc:
        status, error = "failed", str(exc)
    except Exception as exc:
        log.exception("refresh of vacancy %s failed", run_id)
        status, error = "failed", f"{type(exc).__name__}: {exc}"

    async with sessionmaker.begin() as session:
        run = await session.get_one(Run, run_id)
        finished = datetime.now(UTC)
        run.status, run.error = status, error
        run.fetched = run.matched = fetched
        run.updated = updated
        # one-vacancy runs never notify (spec 040 §4.2)
        run.notified_at = run.finished_at = finished
    return status
