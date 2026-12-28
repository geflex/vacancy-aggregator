"""geekjob.ru — GeekJob (spec 012 §4).

Two feeds, chosen by the `qs` param:
- without `qs` — the whole list `/vacancies` (≈250 open vacancies, server-rendered, newest
  first, pages by links): the first card older than `max_age` ends the run; vacancies are picked
  by the local keyword filter;
- with `qs` — the site's search (`/vacancies?qs=python&rm=1&sort=1`), drawn by its JS: cards
  repeat and old ones (years) show up, so old cards are skipped, not an end; more cards come with
  "Показать еще" when the site shows it.

A card opens the vacancy in a new tab (like a person's click: `target=_blank`); the tab is read
and closed. The vacancy page is server-rendered: `article.vacancy` with the header (company,
location, levels, tags, format, salary), the description and a JSON-LD `JobPosting` (date,
employment type, salary). The block "Еще интересные вакансии" below reuses the feed's markup and
is not read.
"""

import contextlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.config.models import WebSource
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    GoneError,
    NormalizedVacancy,
    OldIds,
    RunContext,
    StopReason,
    StoredVacancy,
    Visit,
    on_site,
    source_as,
)
from vacancy_aggregator.connectors.browser import (
    Recorder,
    browser_context,
    check_not_blocked,
    pause,
)
from vacancy_aggregator.connectors.htmltext import html_to_text
from vacancy_aggregator.connectors.human import click, open_start, read_pause
from vacancy_aggregator.connectors.pagedata import (
    job_posting,
    ld_date,
    ld_employment,
    ld_salary,
    ru_date,
)
from vacancy_aggregator.connectors.web_inputs import fetched_at, web_inputs
from vacancy_aggregator.fields import skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://geekjob.ru"
SERVICE_PARAMS = ("sort",)  # set by the collector: dropped from a pasted search URL
MAX_PAGES = 20  # per preset: 20 cards a page in the list
# Card dates are days: a card of `since`'s day may still be newer than `since`.
DAY = timedelta(days=1)

CARD = "#serplist > li.collection-item"
CARD_TITLE = "a.title"
NEXT_PAGE = "ul.pagination li:last-child:not(.disabled) a"
SHOW_MORE = "#showmorebtn"
VACANCY = "article.vacancy"
_ID_RE = re.compile(r"/vacancy/([0-9a-f]{24})")
_LEVELS = {"стаж": "intern", "джун": "junior", "мидл": "middle", "миддл": "middle",
           "сеньор": "senior", "синьор": "senior", "тимлид": "lead", "лид": "lead"}  # fmt: skip
_LEVEL_ORDER = ("intern", "junior", "middle", "senior", "lead")
_EXPERIENCE_RE = re.compile(r"опыт\w*\s+работы\s+от\s+(\d+)", re.I)


@dataclass(frozen=True)
class Card:
    external_id: str
    title: str
    published_at: datetime | None = None

    @property
    def path(self) -> str:
        return f"/vacancy/{self.external_id}"


def parse_cards(html: str, now: datetime) -> list[Card]:
    """Cards of the feed in order, each once (the search repeats cards); ads are not cards."""
    cards: dict[str, Card] = {}
    for node in LexborHTMLParser(html).css(CARD):
        title = node.css_first(CARD_TITLE)
        m = _ID_RE.search(title.attributes.get("href") or "") if title else None
        if title is None or m is None or m.group(1) in cards:
            continue
        date = node.css_first(".datetime-info")
        cards[m.group(1)] = Card(
            m.group(1), title.text().strip(), ru_date(date.text(), now) if date else None
        )
    return list(cards.values())


def _text(node) -> str:
    return " ".join(node.text().split()) if node is not None else ""


def _chips(article, group: str) -> list[str]:
    """Chips of a group of `.tags-list` ("Специализация", "Уровень должности", …)."""
    box = article.css_first(".tags-list")
    if box is None:
        return []
    chips, current = [], None
    for node in box.iter():
        if node.tag == "b":
            current = _text(node)
        elif node.tag == "a" and current == group:
            chips.append(_text(node))
    return [c for c in chips if c]


def parse_detail(html: str, now: datetime) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one."""
    tree = LexborHTMLParser(html)
    article = tree.css_first(VACANCY)
    title = article.css_first("header h1") if article else None
    if article is None or title is None:
        return None
    posting = job_posting(tree) or {}
    company_line = article.css_first("header h5.company-name")
    company = company_line.css_first('a[href^="/company/"]') if company_line else None
    jobformat = article.css_first("header .jobformat")
    description = article.css_first("#vacancy-description")
    return {
        "title": _text(title),
        "company": _text(company) or None,
        "agency": "агентств" in _text(company_line).lower(),
        "location": _text(article.css_first("header .location")) or None,
        "levels": _chips(article, "Уровень должности")
        or [x.strip() for x in _text(article.css_first("header .category")).split("•")],
        "tags": _chips(article, "Специализация"),
        "industry": _chips(article, "Отрасль и сфера применения"),
        "format": [x.strip() for x in jobformat.text(separator="\n").split("\n")]
        if jobformat
        else [],
        "published_at": ld_date(posting.get("datePosted"))
        or ru_date(_text(article.css_first("header .time")), now),
        "salary": ld_salary(posting),
        "employment": ld_employment(posting),
        "description_html": description.html if description is not None else None,
    }


def _seniority(levels: list[str]) -> str | None:
    """The lowest of "Миддл • Сеньор • Тимлид" (spec 012 §4)."""
    found = {
        value
        for level in levels
        for stem, value in _LEVELS.items()
        if level.lower().startswith(stem)
    }
    return next((x for x in _LEVEL_ORDER if x in found), None)


def to_vacancy(external_id: str, detail: dict[str, Any]) -> NormalizedVacancy[WebInputs]:
    formats = [f.lower() for f in detail["format"] if f]
    work_format = [
        value
        for stem, value in (("удал", "remote"), ("офис", "office"), ("гибрид", "hybrid"))
        if any(stem in f for f in formats)
    ]
    employment = "part" if any("частичн" in f for f in formats) else detail["employment"]
    experience = next((int(m.group(1)) for f in formats if (m := _EXPERIENCE_RE.search(f))), None)
    if experience is None and any("без опыта" in f for f in formats):
        experience = 0
    levels = [x for x in detail["levels"] if x]
    metadata: dict[str, Any] = {
        "company": detail["company"],
        "location": [detail["location"]] if detail["location"] else None,
        "work_format": work_format or None,
        "employment": employment,
        "experience_min": experience,
        "seniority": _seniority(levels),
        **detail["salary"],
        "skills": skill_list(detail["tags"]),
        "geekjob.levels": " • ".join(levels) or None,
        "geekjob.industry": detail["industry"] or None,
        "geekjob.relocation": True if any("релокац" in f for f in formats) else None,
        "geekjob.agency": True if detail["agency"] else None,
    }
    html = detail["description_html"]
    return NormalizedVacancy(
        external_id=external_id,
        title=detail["title"] or "(без заголовка)",
        url=f"{BASE}/vacancy/{external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"format": detail["format"], "levels": levels},
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a GeekJob vacancy (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = re.fullmatch(r"/vacancy/([0-9a-f]{24})/?", parts.path) if parts else None
    return (m.group(1), f"{BASE}/vacancy/{m.group(1)}") if m else None


def is_search(params: dict[str, Any]) -> bool:
    return bool(params.get("qs"))


def search_url(params: dict[str, Any]) -> str:
    """The search with `qs`, otherwise the whole list (its filters work only with `qs`)."""
    if not is_search(params):
        return f"{BASE}/vacancies"
    return f"{BASE}/vacancies?{urlencode({**params, 'sort': 1}, doseq=True)}"


def from_inputs(inputs: WebInputs) -> NormalizedVacancy[WebInputs] | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"], fetched_at(inputs))
    if detail is None:
        return None
    item = to_vacancy(inputs["external_id"], detail)
    item.inputs = inputs
    return item


class GeekjobFeedScraper:
    def __init__(
        self,
        ctx: RunContext,
        page: Page,
        recorder: Recorder,
        seen: set[str],
        old: OldIds,
        preset_no: int,
        is_search: bool,
    ) -> None:
        self._ctx = ctx
        self._page = page
        self._recorder = recorder
        self._seen = seen
        self._old = old
        self._preset_no = preset_no
        self._is_search = is_search
        self.stop_reason: StopReason | None = None
        self._pages = Range(MAX_PAGES)

    @property
    def page_no(self) -> int:
        return self._pages.current

    async def __aiter__(self) -> AsyncIterator[NormalizedVacancy[WebInputs]]:
        ctx, page = self._ctx, self._page
        for page_no in self._pages:
            if self._is_search:  # drawn by the site's JS after its request
                with contextlib.suppress(PlaywrightTimeout):
                    await page.locator(CARD).first.wait_for(timeout=15_000)
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html, datetime.now(UTC))
            if not cards:
                if page_no or self._is_search:  # a search may find nothing
                    self.stop_reason = StopReason.NO_CARDS
                    return
                await check_not_blocked(page, "geekjob")
                raise ConnectorError(
                    "geekjob: на странице вакансий нет карточек — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                vid = card.external_id
                if vid in self._seen or vid in self._old:
                    continue
                visit = await ctx.visit(vid, card.title, card.published_at)
                if visit is Visit.KNOWN:
                    continue
                if card.published_at and card.published_at + DAY < ctx.since:
                    if not self._is_search:  # the list is newest first
                        self.stop_reason = StopReason.CAUGHT_UP
                        return
                    self._old.add(vid, card.published_at + DAY)
                    continue
                fresh += 1  # new: the page is not caught up yet
                self._seen.add(vid)
                vacancy = await self._open(card)
                if vacancy.published_at and vacancy.published_at < ctx.since:
                    self._old.add(vid, vacancy.published_at)
                    continue
                yield vacancy
                if len(self._seen) >= ctx.max_items:
                    self.stop_reason = StopReason.MAX_ITEMS
                    return

            if not self._is_search and not fresh:
                self.stop_reason = StopReason.CAUGHT_UP
                return
            if self._pages.is_last_iteration:
                self.stop_reason = StopReason.MAX_PAGES
                return
            more = await (self._show_more() if self._is_search else self._next_page(cards))
            if not more:
                self.stop_reason = StopReason.NO_NEXT_PAGE
                return

    async def _open(self, card: Card) -> NormalizedVacancy[WebInputs]:
        """Click the title: the site opens the vacancy in a new tab; read it and close the tab."""
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy[WebInputs]:
            return self._ctx.partial_vacancy(
                card.external_id,
                card.title,
                f"{BASE}/vacancy/{card.external_id}",
                msg,
                err,
                card.published_at,
            )

        await pause()
        title = page.locator(f'{CARD} {CARD_TITLE}[href="{card.path}"]').first
        try:
            async with page.context.expect_page(timeout=20_000) as new_tab:
                await click(page, title)
            tab = await new_tab.value
        except Exception as exc:
            return partial("vacancy did not open", exc)
        try:
            await tab.locator(f"{VACANCY} h1").wait_for(timeout=20_000)
            html = await tab.content()
            self._recorder.save_page(f"detail-{card.external_id}.html", html)
            vacancy = from_inputs(web_inputs("geekjob", card.external_id, html))
            if vacancy is None:
                await check_not_blocked(tab, "geekjob")
                return partial("no details on a page", None)
            await read_pause(len(vacancy.description_text or ""))
            return vacancy
        except ConnectorError:
            raise
        except Exception as exc:
            await check_not_blocked(tab, "geekjob")
            return partial("vacancy did not load", exc)
        finally:
            await tab.close()

    async def _next_page(self, cards: list[Card]) -> bool:
        page = self._page
        link = page.locator(NEXT_PAGE)
        if not await link.count() or not await link.first.is_visible():
            self._ctx.log.info("No 'next page' button found")
            return False
        await pause()
        self._ctx.log.info("Clicking the 'next page' button")
        await click(page, link.first)
        await page.wait_for_function(
            f"""() => {{
                const a = document.querySelector("{CARD} {CARD_TITLE}");
                return a && a.getAttribute('href') !== {cards[0].path!r};
            }}""",
            timeout=20_000,
        )
        return True

    async def _show_more(self) -> bool:
        page = self._page
        button = page.locator(SHOW_MORE)
        if not await button.count() or not await button.first.is_visible():
            self._ctx.log.info("No 'show more' button found")
            return False
        count = await page.locator(CARD).count()
        await pause()
        self._ctx.log.info("Clicking the 'show more' button")
        await click(page, button.first)
        await page.wait_for_function(
            f"() => document.querySelectorAll({CARD!r}).length > {count}", timeout=20_000
        )
        return True


class GeekjobConnector(Connector):
    platform: ClassVar[str] = "geekjob"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy[WebInputs]]:
        recorder = Recorder(ctx)
        old = OldIds(ctx.cursor, ctx.since)
        seen: set[str] = set()
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(source_as(ctx, WebSource).search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                search = is_search(params)
                await open_start(page, search_url(params), site="geekjob")
                feed = GeekjobFeedScraper(ctx, page, recorder, seen, old, preset_no, search)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

        ctx.set_cursor({"old": old.dump()})

    async def fetch_one(
        self, ctx: RunContext, vacancy: StoredVacancy
    ) -> NormalizedVacancy[WebInputs] | None:
        url = vacancy.url or f"{BASE}/vacancy/{vacancy.external_id}"
        async with browser_context(ctx) as page:
            response = await open_start(page, url, site="geekjob")
            html = await page.content()
        item = from_inputs(web_inputs("geekjob", vacancy.external_id, html))
        if item is None and response is not None and response.status in (404, 410):
            raise GoneError(f"geekjob: вакансия {vacancy.external_id} — HTTP {response.status}")
        return item
