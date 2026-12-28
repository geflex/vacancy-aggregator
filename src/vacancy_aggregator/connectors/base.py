"""Connector contract (plan §4.1). Connectors never touch the database."""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import SplitResult, urlsplit

from vacancy_aggregator.config import EnvSettings, Settings, SourceConfig
from vacancy_aggregator.config.models import SourceBase
from vacancy_aggregator.connectors.failures import Failure
from vacancy_aggregator.vacancy import NormalizedVacancy as NormalizedVacancy  # re-export
from vacancy_aggregator.vacancy import WebInputs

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
    failure: Failure | None = None

    def for_run(self, env: EnvSettings, source: str, run_id: int, trigger: str) -> "FetchOptions":
        failure = Failure(env.data_dir, source, run_id, trigger) if env.save_failures else None
        return replace(self, failure=failure)

    async def save_error(self, exc: Exception, url: str | None = None) -> None:
        if self.failure is not None:
            await self.failure.capture(exc, url)


DEFAULT_OPTIONS = FetchOptions()


class Visit(Enum):
    """What to do with a card of the search (spec 036 §4.1): only unknown cards are opened."""

    NEW = "new"  # unknown: open it
    KNOWN = "known"  # known or excluded: skip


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

    def partial_vacancy(
        self,
        external_id: str,
        title: str,
        url: str,
        message: str,
        exc: Exception | None,
        published_at: datetime | None = None,
    ) -> NormalizedVacancy[WebInputs]:
        error = f"{self.source.platform}: vacancy {external_id}: {message}"
        if exc is not None:
            error += f": {type(exc).__name__}: {exc}"
        self.log.warning("%s", error)
        return NormalizedVacancy(
            external_id=external_id,
            title=title,
            url=url,
            published_at=published_at,
            partially_fetched=True,
            error=error,
        )

    async def visit(
        self, external_id: str, title: str | None = None, published_at: datetime | None = None
    ) -> Visit:
        """The card's fate: `title` and `published_at` as the search shows them, if it does."""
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


OLD_IDS_KEPT = 1000


class OldIds:
    """Vacancies found older than `max_age`, kept in the cursor under `old` (spec 003 §2).

    An id is skipped without opening only while its publication date is before `since`: a
    longer `max_age` brings such vacancies back. Entries are `[id, ISO date]`; bare ids from
    older cursors have no date and are opened once more.
    """

    def __init__(self, cursor: Cursor | None, since: datetime) -> None:
        self.since = since
        self._dates: dict[str, datetime] = {}
        for entry in (cursor or {}).get("old") or []:
            if isinstance(entry, list) and len(entry) == 2:
                try:
                    self._dates[str(entry[0])] = datetime.fromisoformat(entry[1])
                except (TypeError, ValueError):
                    continue

    def __contains__(self, external_id: object) -> bool:
        date = self._dates.get(external_id) if isinstance(external_id, str) else None
        return date is not None and date < self.since

    def add(self, external_id: str, published_at: datetime) -> None:
        self._dates.pop(external_id, None)  # the newest goes last, the oldest is dropped first
        self._dates[external_id] = published_at

    def dump(self) -> list[list[str]]:
        """For the cursor: the last `OLD_IDS_KEPT` ids still older than `since`."""
        kept = [[vid, date.isoformat()] for vid, date in self._dates.items() if date < self.since]
        return kept[-OLD_IDS_KEPT:]


@dataclass(frozen=True)
class StoredVacancy:
    """What a connector gets to refresh one vacancy (spec §8.3)."""

    external_id: str
    url: str | None
    title: str
    raw: dict[str, Any] | None


class ConnectorError(Exception):
    """Failure of a whole source run; the message is shown to the user as is."""


class UnavailableError(ConnectorError):
    """The platform is up and served its own page, but this resource is closed to us.

    hh.ru answers 403 for a vacancy hidden from search with an ordinary site page (not a
    captcha): the vacancy is gone for us, not the site (spec 029 §4.4).
    """


class GoneError(ConnectorError):
    """The platform definitively has no such vacancy (spec 036 §5.1): `404`/`410` with no page
    to parse. An uncertain miss is `fetch_one` returning None instead."""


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


class StopReason(Enum):
    MAX_ITEMS = "MAX_ITEMS"
    MAX_PAGES = "MAX_PAGES"
    NO_NEXT_PAGE = "NO_NEXT_PAGE"
    CAUGHT_UP = "CAUGHT_UP"
    NO_CARDS = "NO_CARDS"
