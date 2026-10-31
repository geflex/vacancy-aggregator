"""A vacancy's data from the platform page its post links to (spec 005).

A post (Telegram) with a link to exactly one vacancy of a `follow_links` platform takes the title,
description and metadata of that vacancy, opened by the platform's connector like a refresh of one
vacancy. The post stays in `raw.post`, the platform data and the attempts in `raw.follow`, so a
re-read post gets the stored data back without opening the page again, and a failed attempt is
retried from `raw.post` on later runs. Redirect links of the platforms are expanded first (the
`Location` they lead to, kept in `raw.follow.redirects`). A telegra.ph article (`telegraph`,
§3.1) is followed the same way, when the post links to no platform vacancy.
"""

import dataclasses
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urljoin

import httpx
from pydantic import TypeAdapter
from sqlalchemy import Integer, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import PLATFORMS, EnvSettings, Settings, SourceConfig
from vacancy_aggregator.connectors.base import (
    DEFAULT_OPTIONS,
    ConnectorError,
    FetchOptions,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
)
from vacancy_aggregator.connectors.registry import is_redirect, vacancy_ref
from vacancy_aggregator.db.models import Vacancy
from vacancy_aggregator.domain.vacancies import excluded_ids

FOLLOW_ATTEMPTS = 3  # failed openings of one link before giving up
RETRIES_PER_RUN = 10
REDIRECT_TIMEOUT = 15.0
ARTICLES = "telegraph"  # telegra.ph articles: followed only without a platform vacancy (§3.1)

_URL_RE = re.compile(r"https?://[^\s<>\"'`)\]]+")


@dataclass(frozen=True)
class Target:
    platform: str
    external_id: str
    url: str  # canonical link to the platform vacancy
    redirects: dict[str, str | None] = field(default_factory=dict, compare=False)

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.external_id}"


def links_of(item: NormalizedVacancy) -> list[str]:
    """Every link of a post: buttons and text links (`tg.links`), then URLs in its text."""
    links = list(item.metadata.get("tg.links") or [])
    links += [u.rstrip(".,;:!?") for u in _URL_RE.findall(item.description_text or "")]
    return list(dict.fromkeys(links))


def find_target(
    item: NormalizedVacancy,
    platforms: Iterable[str],
    redirects: Mapping[str, str | None] | None = None,
) -> Target | None:
    """The one platform vacancy the post links to; none or several different -> None (§3).
    Without platform vacancies — the one telegra.ph article (§3.1).
    `redirects`: where the post's redirect links lead, used in their place."""
    redirects = redirects or {}
    vacancies: dict[tuple[str, str], str] = {}
    articles: dict[tuple[str, str], str] = {}
    for link in links_of(item):
        url = redirects.get(link) or link
        for platform in platforms:
            if ref := vacancy_ref(platform, url):
                found_in = articles if platform == ARTICLES else vacancies
                found_in.setdefault((platform, ref[0]), ref[1])
                break
    found = vacancies or articles
    if len(found) != 1:
        return None
    ((platform, external_id), url), *_ = found.items()
    return Target(platform, external_id, url, dict(redirects))


async def location(url: str, transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    """Where a redirect link leads: one hop, the page itself is not loaded; no redirect -> None."""
    async with httpx.AsyncClient(timeout=REDIRECT_TIMEOUT, transport=transport) as client:
        response = await client.get(url, follow_redirects=False)
    target = response.headers.get("location") if response.is_redirect else None
    return urljoin(url, target) if target else None


def dump(item: NormalizedVacancy) -> dict[str, Any]:
    data = dataclasses.asdict(item)
    if item.published_at is not None:
        data["published_at"] = item.published_at.isoformat()
    return data


def load(data: dict[str, Any]) -> NormalizedVacancy:
    fields = {f.name for f in dataclasses.fields(NormalizedVacancy)}
    item = NormalizedVacancy(**{k: v for k, v in data.items() if k in fields})
    if isinstance(item.published_at, str):
        item.published_at = datetime.fromisoformat(item.published_at)
    return item


def post_of(item: NormalizedVacancy) -> NormalizedVacancy:
    """The post itself, whether or not platform data was laid over it."""
    raw = item.raw or {}
    return load(raw["post"]) if "follow" in raw else item


def _follow(target: Target, attempts: int, error: str | None) -> dict[str, Any]:
    follow = {"target": target.key, "url": target.url, "attempts": attempts, "error": error}
    return follow | ({"redirects": target.redirects} if target.redirects else {})


def with_redirects(post: NormalizedVacancy, redirects: dict[str, str | None]) -> NormalizedVacancy:
    """The post without a target, its expanded redirects remembered for a re-read post (§3)."""
    follow = {"target": None, "redirects": redirects}
    return dataclasses.replace(post, raw={"post": dump(post), "follow": follow})


def apply_followed(
    post: NormalizedVacancy, data: NormalizedVacancy, target: Target
) -> NormalizedVacancy:
    """The platform data replaces the post's (§4); the post's link, date and `tg.*` stay."""
    own = {k: v for k, v in post.metadata.items() if k.startswith("tg.")}
    follow = _follow(target, 0, None)
    return dataclasses.replace(
        post,
        title=data.title or post.title,  # an article may have no title (§4)
        description_text=data.description_text,
        description_html=data.description_html,
        metadata={**data.metadata, **own},
        is_archived=data.is_archived,
        followed_url=target.url,
        raw={"post": dump(post), "follow": follow | {"data": dump(data)}},
    )


def not_followed(
    post: NormalizedVacancy, target: Target, attempts: int, error: str | None
) -> NormalizedVacancy:
    """The post's own data, with the failed attempt remembered for a retry."""
    follow = _follow(target, attempts, error)
    return dataclasses.replace(
        post, followed_url=None, raw={"post": dump(post), "follow": follow | {"data": None}}
    )


def keyword_text(item: NormalizedVacancy) -> str:
    """Keywords are looked for in the post and in the platform data (§4)."""
    text = f"{item.title}\n{item.description_text or ''}"
    post = post_of(item)
    if post is not item:
        text += f"\n{post.title}\n{post.description_text or ''}"
    return text


@dataclass
class Follower:
    """Opens platform vacancies for one run of a source with `follow_links`."""

    settings: Settings
    env: EnvSettings
    sessionmaker: async_sessionmaker[AsyncSession]
    connector_factory: Any  # runs.pipeline.ConnectorFactory
    log: logging.Logger
    options: FetchOptions = DEFAULT_OPTIONS
    errors: list[str] = dataclasses.field(default_factory=list)
    # The source following the links: the context for targets that are no source's (telegraph).
    source: SourceConfig | None = None

    async def follow_batch(
        self,
        source_id: str,
        platforms: list[str],
        items: list[NormalizedVacancy],
        since: datetime,
    ) -> None:
        """Lay platform data over the items in place (stored data first, else open the page).
        Excluded and too old items are left alone: the run drops them anyway."""
        fresh = [
            i
            for i, item in enumerate(items)
            if (item.published_at is None or item.published_at >= since)
            and (find_target(item, platforms) or any(map(is_redirect, links_of(item))))
        ]
        if not fresh:
            return
        async with self.sessionmaker() as session:
            ids = [items[i].external_id for i in fresh]
            excluded = await excluded_ids(session, source_id, ids)
            stored = await _stored_follow(session, source_id, ids)
        for i in fresh:
            post, prev = items[i], stored.get(items[i].external_id) or {}
            if post.external_id in excluded:
                continue
            target, redirects = await self.find(post, platforms, prev.get("redirects") or {})
            if target is None:
                if redirects:
                    items[i] = with_redirects(post, redirects)
                continue
            same = prev.get("target") == target.key
            if same and prev.get("data"):
                items[i] = apply_followed(post, load(prev["data"]), target)
            elif same and prev.get("attempts", 0) >= FOLLOW_ATTEMPTS:
                items[i] = not_followed(post, target, prev["attempts"], prev.get("error"))
            else:
                items[i] = await self.follow(post, target, prev.get("attempts", 0) if same else 0)

    async def find(
        self,
        post: NormalizedVacancy,
        platforms: list[str],
        known: Mapping[str, str | None] | None = None,
    ) -> tuple[Target | None, dict[str, str | None]]:
        """The post's target after expanding its redirect links (`known`: expanded before, not
        asked again); a link that failed to expand is left as is and counted as an error."""
        known = known or {}
        redirects: dict[str, str | None] = {}
        for url in filter(is_redirect, links_of(post)):
            if url in known:
                redirects[url] = known[url]
                continue
            try:
                redirects[url] = await location(url)
            except httpx.HTTPError as exc:
                self.errors.append(
                    f"{url}: не удалось раскрыть ссылку ({exc or type(exc).__name__})"
                )
        return find_target(post, platforms, redirects), redirects

    async def follow(
        self, post: NormalizedVacancy, target: Target, attempts: int
    ) -> NormalizedVacancy:
        """Open the platform vacancy; on failure keep the post's data and count the attempt."""
        connector = None
        try:
            connector = self.connector_factory(target.platform)
            stored = StoredVacancy(target.external_id, target.url, post.title, None)
            data = await connector.fetch_one(self._context(target.platform), stored)
        except Exception as exc:
            if not isinstance(exc, ConnectorError):
                self.log.exception("following %s failed", target.url)
            error = str(exc) or type(exc).__name__
            self.errors.append(f"{target.url}: {error}")
            return not_followed(post, target, attempts + 1, error)
        finally:
            if connector is not None:
                await connector.close()
        if data is None:
            error = "статьи нет" if target.platform == ARTICLES else "вакансии нет на площадке"
            self.errors.append(f"{target.url}: {error}")
            return not_followed(post, target, FOLLOW_ATTEMPTS, error)  # no point in retrying
        data.external_id = target.external_id
        return apply_followed(post, data, target)

    async def pending(
        self, source_id: str, skip: set[str]
    ) -> list[tuple[NormalizedVacancy, Target, int]]:
        """Stored vacancies of the source whose link failed to open, to retry (newest first);
        `skip`: external ids already tried in this run."""
        follow = Vacancy.raw["follow"]
        stmt = (
            select(Vacancy.raw)
            .where(
                Vacancy.source_id == source_id,
                Vacancy.external_id.not_in(skip),
                Vacancy.followed_url.is_(None),
                follow["target"].astext.is_not(None),
                follow["attempts"].astext.cast(Integer) < FOLLOW_ATTEMPTS,
            )
            .order_by(Vacancy.id.desc())
            .limit(RETRIES_PER_RUN)
        )
        async with self.sessionmaker() as session:
            rows = list(await session.scalars(stmt))
        result = []
        for raw in rows:
            platform, external_id = raw["follow"]["target"].split(":", 1)
            redirects = raw["follow"].get("redirects") or {}
            target = Target(platform, external_id, raw["follow"]["url"], redirects)
            result.append((load(raw["post"]), target, raw["follow"]["attempts"]))
        return result

    def _context(self, platform: str) -> RunContext:
        """The platform's source from settings (profile, proxy, pace), or one with defaults;
        for telegra.ph — the source following the link (no profile or pace of its own)."""
        source = next((s for s in self.settings.sources if s.platform == platform), None)
        if source is None and platform not in PLATFORMS and self.source is not None:
            source = self.source
        if source is None:
            source = TypeAdapter(SourceConfig).validate_python(
                {"id": platform, "platform": platform}
            )
        return one_vacancy_context(source, self.settings, self.env, self.options)


def one_vacancy_context(
    source: SourceConfig, settings: Settings, env: EnvSettings, options: FetchOptions
) -> RunContext:
    """A run context for opening one vacancy of the source (refresh, following a link)."""
    return RunContext(
        source=source,
        settings=settings,
        env=env,
        keywords=[],
        cursor=None,
        since=datetime.now(UTC) - timedelta(days=36500),
        max_items=1,
        known=_never_known,
        log=logging.getLogger(f"vacancy_aggregator.source.{source.id}"),
        options=options,
        request_delay=settings.request_delay_for(source),
        block_resources=settings.block_resources_for(source),
    )


async def _never_known(_: str) -> bool:
    return False


async def _stored_follow(
    session: AsyncSession, source_id: str, external_ids: list[str]
) -> dict[str, dict[str, Any]]:
    rows = await session.execute(
        select(Vacancy.external_id, Vacancy.raw["follow"]).where(
            Vacancy.source_id == source_id, Vacancy.external_id.in_(external_ids)
        )
    )
    return {external_id: follow for external_id, follow in rows if follow}
