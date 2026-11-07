"""Connector contract (plan §4.1). Connectors never touch the database."""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import SplitResult, urlsplit

from vacancy_aggregator.config import EnvSettings, Settings, SourceConfig
from vacancy_aggregator.config.models import SourceBase

Cursor = dict[str, Any]


def on_site(url: str, base: str) -> SplitResult | None:
    """The parsed `url` if it is on the site of `base` or its subdomain (spb.hh.ru, www.)."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    root = ".".join((urlsplit(base).hostname or "").split(".")[-2:])
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not (host == root or host.endswith("." + root)):
        return None
    return parts


@dataclass
class NormalizedVacancy:
    external_id: str
    title: str
    url: str | None = None
    description_text: str | None = None
    description_html: str | None = None
    published_at: datetime | None = None
    # Normalized fields (domain.fields) plus flat platform extras like `tg.views`.
    metadata: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] | None = None
    is_archived: bool = False
    # Spec 005: the platform vacancy the data was taken from (a link in a post).
    followed_url: str | None = None


@dataclass(frozen=True)
class FetchOptions:
    headed: bool = False  # visible browser for debugging
    trace: bool = False  # Playwright trace into data/traces/
    record_dir: Path | None = None  # save raw pages/responses as test fixtures


DEFAULT_OPTIONS = FetchOptions()


@dataclass
class RunContext:
    source: SourceConfig
    settings: Settings
    env: EnvSettings
    keywords: list[str]
    cursor: Cursor | None
    # now - max_age: older vacancies are never collected; connectors stop going back here.
    since: datetime
    max_items: int
    # True if (source, external_id) is already stored or excluded: lets connectors stop early.
    known: Callable[[str], Awaitable[bool]]
    log: logging.Logger
    options: FetchOptions = DEFAULT_OPTIONS
    # Crawl pace (spec §6.0), applied by connectors.browser.
    request_delay: tuple[float, float] = (1.5, 4.0)
    block_resources: bool = False
    new_cursor: Cursor | None = None

    def set_cursor(self, cursor: Cursor) -> None:
        """Cursor to persist if the run finishes without a connector error."""
        self.new_cursor = cursor


def source_as[S: SourceBase](ctx: RunContext, kind: type[S]) -> S:
    """`ctx.source` as the kind of source the connector collects from."""
    if not isinstance(ctx.source, kind):
        raise ConnectorError(
            f"источник {ctx.source.id!r} ({ctx.source.platform}) — не {kind.__name__}"
        )
    return ctx.source


@dataclass(frozen=True)
class StoredVacancy:
    """What a connector gets to refresh one vacancy (spec §8.3)."""

    external_id: str
    url: str | None
    title: str
    raw: dict[str, Any] | None


class ConnectorError(Exception):
    """Failure of a whole source run; the message is shown to the user as is."""


class Connector(ABC):
    platform: ClassVar[str]

    @abstractmethod
    def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        """Yield vacancies newest first. May yield already known ones (they are upserted)."""

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        """The vacancy again from the platform (opening its own link); None if it is gone."""
        raise ConnectorError(f"{self.platform}: обновление одной вакансии не поддерживается")

    async def close(self) -> None:  # noqa: B027 - optional hook
        """Release clients/browsers."""
