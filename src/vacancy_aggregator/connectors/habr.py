"""career.habr.com — Хабр Карьера (spec 012 §3).

Like a person in a browser: open the search page of a preset (`/vacancies?<params>&sort=date`),
Ctrl+click the title of each new card — the vacancy opens in a new tab — read it, close the tab,
turn pages with the "next" link of the pagination. The list stays on its page: Back is not used,
it would reload the feed from its first page (spec 003 §4).

The feed is sorted by date (`sort=date`, set by the collector) and every card has its date
(`time[datetime]`), so the first card older than `max_age` ends the preset without opening it.
The vacancy page has chips "Требования" (specialization, grade, skills) and "Условия" (cities,
"Можно удалённо"), the description and a JSON-LD `JobPosting` (salary, employment type).
An archived vacancy answers HTTP 200 with the «Вакансия в архиве» block instead of vacancy data
(HTTP 410 too).
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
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
from vacancy_aggregator.connectors.human import click, open_start, read_pause, vacancy_tab
from vacancy_aggregator.connectors.pagedata import (
    job_posting,
    ld_date,
    ld_employment,
    ld_remote,
    ld_salary,
)
from vacancy_aggregator.connectors.web_inputs import web_inputs, with_inputs
from vacancy_aggregator.fields import skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://career.habr.com"
SERVICE_PARAMS = ("sort", "page")  # set by the collector: dropped from a pasted search URL
MAX_PAGES = 20  # per preset, 25 cards each

CARD = "[data-vacancy-card][data-vacancy-id]"
CARD_TITLE = "a.vacancy-card__title-link"
NEXT_PAGE = "a.with-pagination__side-button--next"
TITLE = "h1.page-title__title"
_ID_RE = re.compile(r"/vacancies/(\d+)")
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead"}  # fmt: skip


@dataclass(frozen=True)
class Card:
    external_id: str
    title: str
    published_at: datetime | None = None

    @property
    def path(self) -> str:
        return f"/vacancies/{self.external_id}"


def _iso(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value).astimezone(UTC) if value else None
    except ValueError:
        return None


def parse_cards(html: str) -> list[Card]:
    cards = []
    for node in LexborHTMLParser(html).css(CARD):
        vid = node.attributes.get("data-vacancy-id") or ""
        if not vid.isdigit():
            continue
        title = node.css_first(CARD_TITLE)
        date = node.css_first(".vacancy-card__date time")
        cards.append(
            Card(
                vid,
                title.text().strip() if title else "",
                _iso(date.attributes.get("datetime")) if date else None,
            )
        )
    return list({c.external_id: c for c in cards}.values())


def _section(tree: LexborHTMLParser, name: str):
    for section in tree.css(".content-section"):
        heading = section.css_first("h2")
        if heading is not None and heading.text().strip() == name:
            return section
    return None


def archived_page(html: str) -> bool:
    """The page says the vacancy is in the archive (HTTP 200, no vacancy data).

    The server-rendered page has the block inside `article.vacancy-show`, the browser-rendered
    one inside `.archived-section`, so the block itself is matched.
    """
    title = LexborHTMLParser(html).css_first(".no-content__title")
    return title is not None and "архив" in title.text().lower()


def parse_detail(html: str) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one (an archived vacancy has no title)."""
    tree = LexborHTMLParser(html)
    title = tree.css_first(TITLE)
    if title is None:
        return None
    date = tree.css_first(".vacancy-header__date time")
    posting = job_posting(tree) or {}
    published = _iso(date.attributes.get("datetime")) if date else None
    requirements = _section(tree, "Требования")
    labels = (
        [n.text().strip() for n in requirements.css(".chip-with-icon__text")]
        if requirements
        else []
    )
    skills = (
        [n.text().strip() for n in requirements.css(".chip-without-icon__text")]
        if requirements
        else []
    )
    conditions = _section(tree, "Условия")
    terms = [n.text().strip() for n in conditions.css(".basic-chip")] if conditions else []
    company = tree.css_first(".company_name a") or tree.css_first(".vacancy-company__title a")
    description = tree.css_first(".vacancy-description__text .style-ugc")
    return {
        "title": " ".join(title.text().split()),
        "company": company.text().strip() if company else None,
        "published_at": published or ld_date(posting.get("datePosted")),
        "labels": [x for x in labels if x],
        "skills": [s for s in skills if s],
        "terms": [t for t in terms if t],
        "salary": ld_salary(posting),
        "employment": ld_employment(posting),
        "remote": ld_remote(posting),
        "description_html": description.html if description is not None else None,
    }


def to_vacancy(external_id: str, detail: dict[str, Any]) -> NormalizedVacancy:
    seniority = next(
        (_SENIORITY[x.lower()] for x in detail["labels"] if x.lower() in _SENIORITY), None
    )
    specialization = [x for x in detail["labels"] if x.lower() not in _SENIORITY]
    remote = detail["remote"] or any("удал" in t.lower() for t in detail["terms"])
    location = [t for t in detail["terms"] if "удал" not in t.lower()]
    employment = detail["employment"]
    if any("неполн" in t.lower() for t in detail["terms"]):
        employment = "part"
    metadata: dict[str, Any] = {
        "company": detail["company"],
        "location": location or None,
        "work_format": ["remote"] if remote else None,
        "seniority": seniority,
        "employment": employment,
        **detail["salary"],
        "skills": skill_list(detail["skills"]),
        "habr.specialization": specialization or None,
    }
    html = detail["description_html"]
    return NormalizedVacancy(
        external_id=external_id,
        title=detail["title"] or "(без заголовка)",
        url=f"{BASE}/vacancies/{external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"labels": detail["labels"], "terms": detail["terms"]},
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a Habr Career vacancy (spec 005 §3)."""
    parts = on_site(url, BASE)
    if parts is None or parts.hostname not in ("career.habr.com", "www.career.habr.com"):
        return None
    m = re.fullmatch(r"/vacancies/(\d+)/?", parts.path)
    return (m.group(1), f"{BASE}/vacancies/{m.group(1)}") if m else None


def search_url(params: dict[str, Any]) -> str:
    query = {"type": "all", **params, "sort": "date"}
    return f"{BASE}/vacancies?{urlencode(query, doseq=True)}"


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"])
    if detail is None:
        return None
    return with_inputs(to_vacancy(inputs["external_id"], detail), inputs)


class HabrFeedScraper:
    def __init__(
        self,
        ctx: RunContext,
        page: Page,
        recorder: Recorder,
        seen: set[str],
        old: OldIds,
        preset_no: int,
    ) -> None:
        self._ctx = ctx
        self._page = page
        self._recorder = recorder
        self._seen = seen
        self._old = old
        self._preset_no = preset_no
        self.stop_reason: StopReason | None = None
        self._pages = Range(MAX_PAGES)

    @property
    def page_no(self) -> int:
        return self._pages.current

    async def __aiter__(self) -> AsyncIterator[NormalizedVacancy]:
        page, ctx = self._page, self._ctx

        for page_no in self._pages:
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html)
            if not cards:
                if page_no or "не найдено" in html.lower() or "Найдено 0" in html:
                    break
                await check_not_blocked(page, "habr")
                raise ConnectorError(
                    "habr: на странице поиска нет карточек вакансий — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                vid = card.external_id
                # Sorted by date: the first card older than max_age ends the preset.
                if card.published_at and card.published_at < ctx.since:
                    self.stop_reason = StopReason.CAUGHT_UP
                    return
                if vid in self._seen or vid in self._old:
                    continue
                visit = await ctx.visit(vid, card.title, card.published_at)
                if visit is Visit.KNOWN:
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

            if not fresh:
                self.stop_reason = StopReason.CAUGHT_UP
                return
            if self._pages.is_last_iteration:
                self.stop_reason = StopReason.MAX_PAGES
                return
            if not await self._next_page(cards):
                self.stop_reason = StopReason.NO_NEXT_PAGE
                return

    async def _open(self, card: Card) -> NormalizedVacancy:
        """Ctrl+click the title: the vacancy opens in a new tab; read it and close the tab."""
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id,
                card.title,
                f"{BASE}/vacancies/{card.external_id}",
                msg,
                err,
                card.published_at,
            )

        await pause()
        link = page.locator(f'{CARD} {CARD_TITLE}[href="{card.path}"]')
        if not await link.count():
            return partial("vacancy is no longer in the feed", None)
        try:
            async with vacancy_tab(page, link.first) as tab:
                try:
                    await tab.locator(TITLE).first.wait_for(timeout=20_000)
                except PlaywrightTimeout as exc:
                    await check_not_blocked(tab, "habr")
                    return partial("no title", exc)
                html = await tab.content()
                self._recorder.save_page(f"detail-{card.external_id}.html", html)
                vacancy = from_inputs(web_inputs("habr", card.external_id, html))
                if vacancy is None:
                    await check_not_blocked(tab, "habr")
                    return partial("no details on a page", None)
                await read_pause(len(vacancy.description_text or ""))
                return vacancy
        except PlaywrightTimeout as exc:
            return partial("vacancy did not open", exc)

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
                const card = document.querySelector("{CARD}");
                return card && card.getAttribute('data-vacancy-id') !== {cards[0].external_id!r};
            }}""",
            timeout=20_000,
        )
        return True


class HabrConnector(Connector):
    platform: ClassVar[str] = "habr"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        old = OldIds(ctx.cursor, ctx.since)
        seen: set[str] = set()
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(source_as(ctx, WebSource).search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                await open_start(page, search_url(params), site="habr")
                feed = HabrFeedScraper(ctx, page, recorder, seen, old, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

        ctx.set_cursor({"old": old.dump()})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        url = vacancy.url or f"{BASE}/vacancies/{vacancy.external_id}"
        async with browser_context(ctx) as page:
            response = await open_start(page, url, site="habr")
            html = await page.content()
        if response is not None and response.status == 410:
            # An archived vacancy answers 410 (spec 036 §5.2).
            raise GoneError(f"habr: вакансия {vacancy.external_id} в архиве (HTTP 410)")
        if archived_page(html):
            # The usual archived page: HTTP 200 with the «Вакансия в архиве» block.
            raise GoneError(f"habr: вакансия {vacancy.external_id} в архиве")
        item = from_inputs(web_inputs("habr", vacancy.external_id, html))
        if item is None and response is not None and response.status == 404:
            raise GoneError(f"habr: вакансия {vacancy.external_id} не найдена (HTTP 404)")
        return item
