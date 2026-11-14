"""Connector contract (plan §4.1). Connectors never touch the database."""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import SplitResult, urlsplit

from vacancy_aggregator.config import EnvSettings, Settings, SourceConfig
from vacancy_aggregator.config.models import SourceBase
from vacancy_aggregator.vacancy import NormalizedVacancy as NormalizedVacancy  # re-export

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


@dataclass(frozen=True)
class FetchOptions:
    headed: bool = False  # visible browser for debugging
    trace: bool = False  # Playwright trace into data/traces/
    record_dir: Path | None = None  # save raw pages/responses as test fixtures


DEFAULT_OPTIONS = FetchOptions()


class Visit(Enum):
    """What to do with a card of the search (spec 028 §3.6)."""

    NEW = "new"  # unknown: open it
    RECHECK = "recheck"  # known, in the edit window and due: open it again
    WINDOW = "window"  # known, in the window, not due: skip, but the page is not caught up yet
    KNOWN = "known"  # known outside the window (or excluded): skip


VisitFn = Callable[[str, str | None, datetime | None], Awaitable[Visit]]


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
    # Spec 028 §3.6: decides about known vacancies; none — known ones are skipped.
    visit_fn: VisitFn | None = None

    async def visit(
        self, external_id: str, title: str | None = None, published_at: datetime | None = None
    ) -> Visit:
        """The card's fate: `title` and `published_at` as the search shows them, if it does."""
        if self.visit_fn is not None:
            return await self.visit_fn(external_id, title, published_at)
        return Visit.KNOWN if await self.known(external_id) else Visit.NEW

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
