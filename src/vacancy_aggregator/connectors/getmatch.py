"""getmatch.ru (spec 012 §5).

Like a person in a browser: open the search page of a preset (`/vacancies?sp=python&pa=7d`),
click the title of each new card — the site opens the vacancy in a new tab, read and closed —
and turn pages with the "right" button of the pagination. The feed is drawn by the site's JS.

The site has no text search (`q` is ignored): filters only — sphere `sp`, grade `se`, location
`l`, net salary floor `sa`, period `pa`. The order of the feed by date is not confirmed and card
dates look like "raised" dates, so paging goes on until a page without new cards (or
`MAX_PAGES`); keep the feed short with `pa`. Promoted cards on top repeat vacancies of the feed.

The vacancy page is server-rendered: header (title, company, salary "на руки"/"до налогов"),
location tags, specs rows (grade, English, experience), stack, description. The publication date
and the employment type are only in the JSON-LD `JobPosting` (its `datePosted` has no zone:
Moscow time). An archived vacancy keeps its page with the banner "Вакансия в архиве".
"""

import contextlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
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
from vacancy_aggregator.connectors.pagedata import job_posting, ld_date, ld_employment
from vacancy_aggregator.connectors.web_inputs import web_inputs
from vacancy_aggregator.fields import ENGLISH_LEVELS, skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://getmatch.ru"
SERVICE_PARAMS = ("p", "s")  # page and the site's click label: dropped from a pasted URL
MAX_PAGES = 10  # per preset, 20 cards each

CARD = ".b-vacancy-card"
CARD_TITLE = ".b-vacancy-card-title h3 a"
NEXT_PAGE = ".b-vacancies-list__pagination button[class*='Pagination-module'][class*='__right']"
TITLE = ".b-vacancy-header h1"
TAG = "[class*='tag-module'][class*='__title']"
_ID_RE = re.compile(r"/vacancies/(\d+)(?:-[\w-]*)?(?:[/?#]|$)")
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead", "c-level": "lead", "c_level": "lead"}  # fmt: skip
_WORK_FORMAT = {"удалённо": "remote", "удаленно": "remote", "офис": "office", "гибрид": "hybrid"}
_CURRENCY = {"₽": "RUB", "$": "USD", "€": "EUR"}
_NUMBER_RE = re.compile(r"\d[\d\s]*")


@dataclass(frozen=True)
class Card:
    external_id: str
    href: str
    title: str


def parse_cards(html: str) -> list[Card]:
    """Cards of the feed in order, each once (promoted cards repeat feed vacancies)."""
    cards: dict[str, Card] = {}
    for link in LexborHTMLParser(html).css(f"{CARD} {CARD_TITLE}"):
        href = link.attributes.get("href") or ""
        m = _ID_RE.search(href)
        if m and m.group(1) not in cards:
            cards[m.group(1)] = Card(m.group(1), href, link.text().strip())
    return list(cards.values())


def _clean(text: str) -> str:
    return " ".join(text.replace("‍", "").replace("\xa0", " ").split())


def parse_salary(text: str) -> dict[str, Any]:
    """`от 350 000 ₽/мес на руки`, `250 000 — 300 000 ₽/мес до налогов` -> salary fields."""
    text = _clean(text)
    numbers = [int(re.sub(r"\s", "", n)) for n in _NUMBER_RE.findall(text)]
    if not numbers:
        return {}
    low = text.lower()
    if len(numbers) >= 2:
        out: dict[str, Any] = {"salary_from": numbers[0], "salary_to": numbers[1]}
    elif low.startswith("до "):
        out = {"salary_to": numbers[0]}
    else:
        out = {"salary_from": numbers[0]}
    currency = next((code for sign, code in _CURRENCY.items() if sign in text), None)
    out["salary_currency"] = currency
    out["salary_period"] = "month" if "мес" in low else None
    if "на руки" in low:
        out["salary_gross"] = False
    elif "до налогов" in low:
        out["salary_gross"] = True
    return {k: v for k, v in out.items() if v is not None}


def parse_detail(html: str) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one."""
    tree = LexborHTMLParser(html)
    title = tree.css_first(TITLE)
    if title is None:
        return None
    posting = job_posting(tree) or {}
    company = tree.css_first(".b-vacancy-header h2 a")
    salary = tree.css_first(".b-vacancy-header h3")
    approx = salary is not None and any(
        "скрыл точную вилку" in (n.attributes.get("aria-label") or "")
        for n in salary.css("[aria-label]")
    )
    specs = {}
    for row in tree.css(".b-specs .row"):
        term, value = row.css_first(".b-term"), row.css_first(".b-value")
        if term is not None and value is not None:
            specs[_clean(term.text())] = _clean(value.text(separator=" "))
    banner = tree.css_first(".b-notification_danger")
    description = tree.css_first("section.b-vacancy-description")
    return {
        "title": _clean(title.text()),
        "company": _clean(company.text()) if company else None,
        "salary": _clean(salary.text()) if salary else "",
        "salary_approx": approx,
        "locations": [_clean(n.text()) for n in tree.css(f".b-location {TAG}")],
        "specs": specs,
        "skills": [_clean(n.text()) for n in tree.css(f".b-vacancy-stack-container {TAG}")],
        "published_at": ld_date(posting.get("datePosted")),
        "employment": ld_employment(posting),
        "archived": banner is not None and "архив" in banner.text().lower(),
        "description_html": description.html if description is not None else None,
    }


def _english(value: str | None) -> str | None:
    """`B1 — Intermediate` -> `B1`."""
    if not value:
        return None
    code = value.split()[0].upper()
    if code in ENGLISH_LEVELS:
        return code
    return "native" if "native" in value.lower() else None


def _experience(value: str | None) -> int | None:
    m = re.search(r"\d+", value or "")
    return int(m.group()) if m else None


def to_vacancy(external_id: str, detail: dict[str, Any]) -> NormalizedVacancy:
    specs = detail["specs"]
    work_format, location, relocation = [], [], []
    for tag in detail["locations"]:
        low = tag.lower()
        if low in _WORK_FORMAT:
            work_format.append(_WORK_FORMAT[low])
        elif "переезд" in low:
            relocation.append(tag)
        else:
            location.append(tag.lstrip("📍").strip())
    grade = (specs.get("Уровень") or "").lower().replace(" ", "")
    seniority = next((v for k, v in _SENIORITY.items() if grade.startswith(k)), None)
    specialization = [s.strip() for s in (specs.get("Специализация") or "").split("/")]
    metadata: dict[str, Any] = {
        "company": detail["company"],
        "location": list(dict.fromkeys(location)) or None,
        "work_format": list(dict.fromkeys(work_format)) or None,
        "employment": detail["employment"],
        "experience_min": _experience(specs.get("Требуемый опыт")),
        "seniority": seniority,
        "english_level": _english(specs.get("Английский")),
        **parse_salary(detail["salary"]),
        "skills": skill_list(detail["skills"]),
        "getmatch.specialization": [s for s in specialization if s] or None,
        "getmatch.salary_approx": True if detail["salary_approx"] else None,
        "getmatch.relocation": ", ".join(relocation) or None,
        "getmatch.industry": specs.get("Сфера"),
        "getmatch.company_size": specs.get("Размер"),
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
        raw={"salary": detail["salary"], "locations": detail["locations"], "specs": specs},
        is_archived=detail["archived"],
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a getmatch vacancy, with a slug or without."""
    parts = on_site(url, BASE)
    m = re.fullmatch(r"/vacancies/(\d+)(?:-[\w-]*)?/?", parts.path) if parts else None
    return (m.group(1), f"{BASE}/vacancies/{m.group(1)}") if m else None


def search_url(params: dict[str, Any]) -> str:
    return f"{BASE}/vacancies?{urlencode(params, doseq=True)}" if params else f"{BASE}/vacancies"


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"])
    if detail is None:
        return None
    item = to_vacancy(inputs["external_id"], detail)
    item.inputs = inputs
    return item


class GetmatchFeedScraper:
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
        ctx, page = self._ctx, self._page
        for page_no in self._pages:
            with contextlib.suppress(PlaywrightTimeout):  # drawn by the site's JS
                await page.locator(CARD).first.wait_for(timeout=15_000)
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html)
            if not cards:
                if page_no or "Найдено 0" in html or "ничего не найдено" in html.lower():
                    self.stop_reason = StopReason.NO_CARDS
                    return
                await check_not_blocked(page, "getmatch")
                raise ConnectorError(
                    "getmatch: на странице поиска нет карточек вакансий — возможно, изменился сайт"
                )
            fresh = 0
            for card in cards:
                vid = card.external_id
                if vid in self._seen or vid in self._old:
                    continue
                visit = await ctx.visit(vid, card.title, None)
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
        """Click the title: the site opens the vacancy in a new tab; read it and close the tab."""
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, f"{BASE}/vacancies/{card.external_id}", msg, err
            )

        await pause()
        title = page.locator(f'{CARD} {CARD_TITLE}[href="{card.href}"]').first
        try:
            async with page.context.expect_page(timeout=20_000) as new_tab:
                await click(page, title)
            tab = await new_tab.value
        except Exception as exc:
            return partial("vacancy did not open", exc)
        try:
            await tab.locator(TITLE).wait_for(timeout=20_000)
            html = await tab.content()
            self._recorder.save_page(f"detail-{card.external_id}.html", html)
            vacancy = from_inputs(web_inputs("getmatch", card.external_id, html))
            if vacancy is None:
                await check_not_blocked(tab, "getmatch")
                return partial("no details on a page", None)
            await read_pause(len(vacancy.description_text or ""))
            return vacancy
        except ConnectorError:
            raise
        except Exception as exc:
            await check_not_blocked(tab, "getmatch")
            return partial("vacancy did not load", exc)
        finally:
            await tab.close()

    async def _next_page(self, cards: list[Card]) -> bool:
        page = self._page
        button = page.locator(NEXT_PAGE)
        if not await button.count() or not await button.first.is_enabled():
            self._ctx.log.info("No 'next page' button found")
            return False
        await pause()
        self._ctx.log.info("Clicking the 'next page' button")
        await click(page, button.first)
        await page.wait_for_function(
            f"""() => {{
                const a = document.querySelector("{CARD} {CARD_TITLE}");
                return a && a.getAttribute('href') !== {cards[0].href!r};
            }}""",
            timeout=20_000,
        )
        return True


class GetmatchConnector(Connector):
    platform: ClassVar[str] = "getmatch"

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
                await open_start(page, search_url(params), site="getmatch")
                feed = GetmatchFeedScraper(ctx, page, recorder, seen, old, preset_no)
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
            response = await open_start(page, url, site="getmatch")
            html = await page.content()
        item = from_inputs(web_inputs("getmatch", vacancy.external_id, html))
        if item is None and response is not None and response.status in (404, 410):
            raise GoneError(f"getmatch: вакансия {vacancy.external_id} — HTTP {response.status}")
        return item
