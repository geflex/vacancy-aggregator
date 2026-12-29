"""Adding a vacancy by a link (spec 023).

The API queues a run of the `manual` source with the link (`runs.link`); the worker opens the
page with the platform's connector, like a refresh of one vacancy (spec 001 §8.3), and stores it
in `manual` under the page's key (`domain.same_page`). A Telegram post is read with the Telegram
session and its link to a platform vacancy (or a telegra.ph article) is followed (spec 005).
A refresh of such a vacancy is the same run with the vacancy set.
"""

import dataclasses
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import TypeAdapter
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings, SourceConfig
from vacancy_aggregator.config.models import FOLLOW_PLATFORMS, MANUAL_SOURCE_ID
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    ConnectorError,
    FetchOptions,
    NormalizedVacancy,
    StoredVacancy,
    UnavailableError,
)
from vacancy_aggregator.connectors.registry import is_redirect, page_platforms, vacancy_ref
from vacancy_aggregator.db.models import Run, Vacancy
from vacancy_aggregator.domain import revisions
from vacancy_aggregator.domain.same_page import TELEGRAM, find_existing
from vacancy_aggregator.domain.vacancies import upsert_vacancy
from vacancy_aggregator.extract import extract_metadata
from vacancy_aggregator.runs.common import ConnectorFactory
from vacancy_aggregator.runs.follow import (
    ARTICLES,
    Follower,
    location,
    one_vacancy_context,
    with_redirects,
)
from vacancy_aggregator.runs.pipeline import default_connector_factory
from vacancy_aggregator.runs.queue import CHANNEL
from vacancy_aggregator.telegram_links import (
    InvalidTelegramLink,
    TelegramPost,
    parse_post_link,
    parse_telegram_link,
)

log = logging.getLogger(__name__)

TRIGGER = "add_by_link"
FOLLOW_ALL = list(FOLLOW_PLATFORMS)  # a post added by a link follows every platform
NOT_RECOGNIZED = "Ссылка не на вакансию поддерживаемой площадки или пост Telegram"


@dataclass(frozen=True)
class LinkRef:
    """A recognized link: the page and its key (the `external_id` in `manual`)."""

    platform: str  # a web platform, `telegraph` or `telegram`
    key: str
    url: str  # canonical
    post: TelegramPost | None = None


def parse_link(url: str) -> LinkRef | None:
    """A platform vacancy, a telegra.ph article or a Telegram post (spec 023 §2); no network."""
    url = url.strip()
    for platform in page_platforms():
        if ref := vacancy_ref(platform, url):
            return LinkRef(platform, f"{platform}:{ref[0]}", ref[1])
    if post := parse_post_link(url):
        return LinkRef(TELEGRAM, post.key, post.url, post)
    return None


async def resolve_link(
    url: str, transport: httpx.AsyncBaseTransport | None = None
) -> LinkRef | None:
    """`parse_link`, with a platform's redirect link expanded first (one request, spec 005 §3);
    raises `httpx.HTTPError` if it fails to expand."""
    if ref := parse_link(url):
        return ref
    if is_redirect(url.strip()) and (target := await location(url.strip(), transport)):
        ref = parse_link(target)
        return ref if ref is not None and ref.post is None else None
    return None


def _same_chat(source: SourceConfig, post: TelegramPost) -> bool:
    try:
        chat = parse_telegram_link(getattr(source, "url", ""))
    except InvalidTelegramLink:
        return False
    if post.chat.username:
        return (chat.username or "").lower() == post.chat.username.lower()
    return chat.chat_id == post.chat.chat_id


def settings_sources(settings: Settings, ref: LinkRef) -> list[SourceConfig]:
    """Sources whose settings the page may be loaded with (§4.1), the default one first:
    the platform's in `settings.yaml` order; for a post — the chat's own source first."""
    sources = [s for s in settings.sources if s.platform == ref.platform]
    if ref.post is not None:
        own = [s for s in sources if _same_chat(s, ref.post)]
        sources = own + [s for s in sources if s not in own]
    return sources


def settings_source(settings: Settings, ref: LinkRef, chosen: str | None) -> SourceConfig | None:
    """The chosen source, else the default one; None: the platform has no sources."""
    sources = settings_sources(settings, ref)
    return next((s for s in sources if s.id == chosen), sources[0] if sources else None)


def _build_synthetic_source_config(platform: str, **values: Any) -> SourceConfig:
    """A source with the global settings, for a platform without sources of its own."""
    data = {"id": f"by_link_{platform}", "platform": platform, **values}
    return TypeAdapter(SourceConfig).validate_python(data)


async def enqueue_add(session: AsyncSession, url: str, source_id: str | None) -> Run:
    """Queue loading the link (an active run for the same link is reused)."""
    active = await session.scalar(
        select(Run.id).where(
            Run.link == url, Run.vacancy_id.is_(None), Run.status.in_(("queued", "running"))
        )
    )
    if active is not None:
        return await session.get_one(Run, active)
    run = Run(
        source_id=MANUAL_SOURCE_ID,
        batch_id=uuid.uuid4(),
        trigger=TRIGGER,
        status="queued",
        notify=False,
        link=url,
        link_source=source_id,
    )
    session.add(run)
    await session.flush()
    await session.execute(text(f"NOTIFY {CHANNEL}"))  # delivered on commit
    return run


def refresh_link(vacancy: Vacancy) -> tuple[str, str | None] | None:
    """(link, settings source) of a vacancy added by a link; None for any other."""
    if vacancy.source_id != MANUAL_SOURCE_ID:
        return None
    by_link = (vacancy.raw or {}).get("by_link")
    return (by_link["link"], by_link.get("settings_source")) if by_link else None


@dataclass
class Loaded:
    item: NormalizedVacancy | None  # None: no such vacancy/post
    follow_error: str | None = None


async def load(
    ref: LinkRef,
    chosen: str | None,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    connector_factory: ConnectorFactory = default_connector_factory,
    options: FetchOptions = DEFAULT_OPTIONS,
) -> Loaded:
    """Open the page (or read the post and follow its link) with the chosen source's settings."""
    configured = source = settings_source(settings, ref, chosen)
    follow_error = None
    if ref.post is None:
        if source is None:
            # telegra.ph has no sources and no settings of its own: any context will do.
            source = (
                _build_synthetic_source_config(TELEGRAM, url="https://t.me/telegram")
                if (ref.platform == ARTICLES)
                else _build_synthetic_source_config(ref.platform)
            )
        stored = StoredVacancy(ref.key.split(":", 1)[1], ref.url, "", None)
        item = await _fetch_one(connector_factory, ref.platform, source, stored, settings, env,
                                options)  # fmt: skip
        if item is None:
            return Loaded(None)
        item = dataclasses.replace(item, followed_url=ref.url)
    else:
        update = {"url": ref.post.chat_url}
        source = (
            source.model_copy(update=update)
            if source
            else _build_synthetic_source_config(TELEGRAM, **update)
        )
        stored = StoredVacancy(str(ref.post.message_id), ref.url, "", None)
        item = await _fetch_one(connector_factory, TELEGRAM, source, stored, settings, env,
                                options)  # fmt: skip
        if item is None:
            return Loaded(None)
        follower = Follower(
            settings, env, sessionmaker, connector_factory, log, options, source=source
        )
        target, redirects = await follower.find(item, FOLLOW_ALL)
        if target is not None:
            item = await follower.follow(item, target, 0)
        elif redirects:
            item = with_redirects(item, redirects)
        follow_error = follower.errors[0] if follower.errors else None
    # Remembered for a refresh (§4.1): the same settings, while the source is configured.
    by_link = {"link": ref.url, "settings_source": configured.id if configured else None}
    item = dataclasses.replace(
        item, external_id=ref.key, url=ref.url, raw={**(item.raw or {}), "by_link": by_link}
    )
    return Loaded(item, follow_error)


async def _fetch_one(
    connector_factory: ConnectorFactory,
    platform: str,
    source: SourceConfig,
    stored: StoredVacancy,
    settings: Settings,
    env: EnvSettings,
    options: FetchOptions,
) -> NormalizedVacancy | None:
    connector = connector_factory(platform)
    try:
        try:
            return await connector.fetch_one(
                one_vacancy_context(source, settings, env, options), stored
            )
        except UnavailableError:
            return None  # No search card to recover from when adding by link.
    finally:
        await connector.close()


async def add_by_link(
    run_id: int,
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    connector_factory: ConnectorFactory = default_connector_factory,
    options: FetchOptions = DEFAULT_OPTIONS,
) -> str:
    """Execute a queued run with a link: add the vacancy, or refresh it (`run.vacancy_id`)."""
    async with sessionmaker.begin() as session:
        run = await session.get_one(Run, run_id)
        now = datetime.now(UTC)
        run.status, run.started_at, run.progress_at = "running", now, now
        options = options.for_run(env, run.source_id, run_id, run.trigger)
        link, chosen, vacancy_id = run.link or "", run.link_source, run.vacancy_id

    status, error, fetched, created, updated = "success", None, 0, 0, 0
    try:
        ref = await resolve_link(link)
        if ref is None:
            raise ConnectorError(NOT_RECOGNIZED)
        if vacancy_id is None:
            async with sessionmaker() as session:
                vacancy_id = await find_existing(session, ref.key)
            if vacancy_id is not None:  # already there: nothing to load (§3)
                raise _Done
        loaded = await load(ref, chosen, settings, env, sessionmaker, connector_factory, options)
        async with sessionmaker.begin() as session:
            if loaded.item is None:
                gone = "поста нет" if ref.post else "вакансии нет на площадке"
                if vacancy_id is None:
                    raise ConnectorError(gone)
                vacancy = await session.get_one(Vacancy, vacancy_id)
                await revisions.record_closed(session, vacancy, run_id, datetime.now(UTC))
                vacancy.is_archived = True
                error = f"{gone} — помечена архивной"
            else:
                item, fetched = loaded.item, 1
                if vacancy_id is not None:  # a refresh: the stored vacancy, whatever its key
                    item.external_id = (await session.get_one(Vacancy, vacancy_id)).external_id
                own = [u for u in [item.metadata.get("tg.channel")] if u]
                text_ = f"{item.title}\n{item.description_text or ''}"
                extracted = extract_metadata(text_, ignore_usernames=own)
                result = await upsert_vacancy(
                    session,
                    MANUAL_SOURCE_ID,
                    item,
                    extracted,
                    dedup=settings.dedup,
                    revision=revisions.RevisionOrigin(run_id, "by_link"),
                    creation_method="by_link",
                    hiding=settings.hiding,
                )
                vacancy_id = result.vacancy_id
                created = int(result.status == "created")
                updated = int(result.status == "updated")
                if loaded.follow_error:
                    status = "partial"
                    error = f"не удалось открыть ссылку на площадку: {loaded.follow_error}"
    except _Done:
        pass
    except ConnectorError as exc:
        await options.save_error(exc, link)
        status, error = "failed", str(exc)
    except httpx.HTTPError as exc:
        await options.save_error(exc, link)
        status, error = "failed", f"не удалось раскрыть ссылку ({exc or type(exc).__name__})"
    except Exception as exc:
        await options.save_error(exc, link)
        log.exception("adding by link %s failed", link)
        status, error = "failed", f"{type(exc).__name__}: {exc}"

    async with sessionmaker.begin() as session:
        run = await session.get_one(Run, run_id)
        finished = datetime.now(UTC)
        run.status, run.finished_at, run.error = status, finished, error
        run.fetched = run.matched = fetched
        run.created, run.updated = created, updated
        run.notified_at = finished  # one-vacancy runs never notify (spec 040 §4.2)
        if vacancy_id is not None and await session.get(Vacancy, vacancy_id) is not None:
            run.vacancy_id = vacancy_id
    return status


class _Done(Exception):
    """Nothing to load: the vacancy is already there."""
