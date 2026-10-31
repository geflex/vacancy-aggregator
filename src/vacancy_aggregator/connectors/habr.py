"""career.habr.com — Хабр Карьера (spec 012 §3).

Like a person in a browser: open the search page of a preset (`/vacancies?<params>&sort=date`),
click the title of each new card — the vacancy opens in the same tab — read it, go back, turn
pages with the "next" link of the pagination. The site renders pages on the server.

The feed is a client-side app: after Back (and after paging) it shows the cached list first and
then reloads the list from `/api/frontend/vacancies` — the cards are read only once that settled.

The feed is sorted by date (`sort=date`, set by the collector) and every card has its date
(`time[datetime]`), so the first card older than `max_age` ends the preset without opening it.
The vacancy page has chips "Требования" (specialization, grade, skills) and "Условия" (cities,
"Можно удалённо"), the description and a JSON-LD `JobPosting` (salary, employment type).
An archived vacancy answers HTTP 410 without vacancy data.
"""

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser

from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
    on_site,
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
    ld_remote,
    ld_salary,
)
from vacancy_aggregator.domain.fields import skill_list

BASE = "https://career.habr.com"
SERVICE_PARAMS = ("sort", "page")  # set by the collector: dropped from a pasted search URL
MAX_PAGES = 20  # per preset, 25 cards each
OLD_IDS_KEPT = 1000

CARD = "[data-vacancy-card][data-vacancy-id]"
CARD_TITLE = "a.vacancy-card__title-link"
NEXT_PAGE = "a.with-pagination__side-button--next"
TITLE = "h1.page-title__title"
LIST_API = "/api/frontend/vacancies"
SETTLE_POLL_S = 0.5
SETTLE_MAX_S = 10.0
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


async def _reloading_list(page: Page, action: Awaitable[Any]) -> None:
    """Run an action and wait (briefly) for the feed's API response it triggers, if any."""
    response = asyncio.ensure_future(
        page.wait_for_event(
            "response",
            predicate=lambda r: LIST_API in r.url and r.request.method == "GET",
            timeout=SETTLE_MAX_S * 1000,
        )
    )
    try:
        await action
    except BaseException:
        response.cancel()
        raise
    # Served from the cache, or the action does not reload the list: the settle check covers it.
    with contextlib.suppress(PlaywrightTimeout, asyncio.CancelledError):
        await response


async def settled_cards(page: Page) -> list[Card]:
    """The feed's cards once the app stopped re-rendering them: the same non-empty list twice."""
    previous: list[str] | None = None
    cards: list[Card] = []
    for _ in range(int(SETTLE_MAX_S / SETTLE_POLL_S)):
        cards = parse_cards(await page.content())
        ids = [c.external_id for c in cards]
        if ids and ids == previous:
            return cards
        previous = ids
        await asyncio.sleep(SETTLE_POLL_S)
    return cards


class HabrConnector(Connector):
    platform: ClassVar[str] = "habr"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        old_ids: list[str] = list((ctx.cursor or {}).get("old") or [])
        old = set(old_ids)
        seen: set[str] = set()
        async with browser_context(ctx) as page:
            for preset_no, params in enumerate(ctx.source.search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                await open_start(page, search_url(params), site="habr")
                for page_no in range(MAX_PAGES):
                    html = await page.content()
                    recorder.save_page(f"list-p{preset_no}-{page_no}.html", html)
                    cards = parse_cards(html)
                    if not cards:
                        if page_no or "не найдено" in html.lower() or "Найдено 0" in html:
                            break
                        await check_not_blocked(page, "habr")
                        raise ConnectorError(
                            "habr: на странице поиска нет карточек вакансий — "
                            "возможно, изменился сайт"
                        )
                    fresh, reached_old = 0, False
                    for card in cards:
                        vid = card.external_id
                        # Sorted by date: the first card older than max_age ends the preset.
                        if card.published_at and card.published_at < ctx.since:
                            reached_old = True
                            break
                        if vid in seen or vid in old or await ctx.known(vid):
                            continue
                        seen.add(vid)
                        fresh += 1
                        vacancy = await self._open(page, card, cards, page_no, ctx, recorder)
                        if vacancy is None:
                            continue
                        if vacancy.published_at and vacancy.published_at < ctx.since:
                            old.add(vid)
                            old_ids.append(vid)
                            continue
                        yield vacancy
                        if len(seen) >= ctx.max_items:
                            break
                    # A page without new cards means we caught up.
                    if reached_old or not fresh or len(seen) >= ctx.max_items:
                        break
                    if not await self._next_page(page, cards):
                        break
        ctx.set_cursor({"old": old_ids[-OLD_IDS_KEPT:]})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        url = vacancy.url or f"{BASE}/vacancies/{vacancy.external_id}"
        async with browser_context(ctx) as page:
            await open_start(page, url, site="habr")
            detail = parse_detail(await page.content())
        return to_vacancy(vacancy.external_id, detail) if detail else None

    async def _open(
        self,
        page: Page,
        card: Card,
        cards: list[Card],
        page_no: int,
        ctx: RunContext,
        recorder: Recorder,
    ) -> NormalizedVacancy | None:
        """Click the title (the vacancy opens in the same tab), read it, go back to the list."""
        await pause()
        link = page.locator(f'{CARD} {CARD_TITLE}[href="{card.path}"]')
        if not await link.count():
            # The feed changed under us (a vacancy was raised or removed): next run picks it up.
            ctx.log.warning("habr: vacancy %s is no longer in the feed, skipped", card.external_id)
            return None
        await click(page, link.first)
        try:
            await page.wait_for_url(re.compile(re.escape(card.path)), timeout=20_000)
            await page.locator(TITLE).first.wait_for(timeout=20_000)
        except Exception:
            await check_not_blocked(page, "habr")
            ctx.log.warning("habr: vacancy %s did not open, skipped", card.external_id)
            return None
        html = await page.content()
        recorder.save_page(f"detail-{card.external_id}.html", html)
        detail = parse_detail(html)
        vacancy = to_vacancy(card.external_id, detail) if detail else None
        if vacancy is None:
            await check_not_blocked(page, "habr")
            ctx.log.warning("habr: no details on %s", page.url)
        else:
            await read_pause(len(vacancy.description_text or ""))
        # The browser's Back; the list may come from the back-forward cache without load events,
        # and then the app reloads the first page of the feed from its API.
        await _reloading_list(page, page.go_back(wait_until="commit"))
        await self._back_to_page(page, cards, page_no)
        return vacancy

    async def _back_to_page(self, page: Page, cards: list[Card], page_no: int) -> None:
        """Back from a vacancy leads to the first page of the feed: page on to where we were."""
        for _ in range(page_no):
            shown = await settled_cards(page)
            if shown and shown[0].external_id == cards[0].external_id:
                return
            if not shown or not await self._next_page(page, shown):
                break
        shown = await settled_cards(page)
        if page_no and (not shown or shown[0].external_id != cards[0].external_id):
            raise ConnectorError("habr: не удалось вернуться на страницу выдачи")

    async def _next_page(self, page: Page, cards: list[Card]) -> bool:
        link = page.locator(NEXT_PAGE)
        if not await link.count() or not await link.first.is_visible():
            return False
        await pause()
        await _reloading_list(page, click(page, link.first))
        await page.wait_for_function(
            f"""() => {{
                const card = document.querySelector("{CARD}");
                return card && card.getAttribute('data-vacancy-id') !== {cards[0].external_id!r};
            }}""",
            timeout=20_000,
        )
        await settled_cards(page)
        return True
