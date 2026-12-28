"""hh.ru via the website (plan §4.4, spec §3.1, spec 003 §4-§5).

The API's vacancy search needs an application token, so we use the site like a person: open the
search page of a preset (`/search/vacancy?<params>&order_by=publication_time`, 20 cards per page),
click a vacancy title — hh opens it in a new tab — read it, close the tab, turn pages with
"дальше". Two popups are answered on the way (cookies, "Ваш регион — Москва?").

Cards carry no date; the vacancy page has a JSON-LD `JobPosting` (publication date, description,
employer, place) and `data-qa` fields. The Magritte layout keeps experience, employment, formats,
schedule and hiring formats in the "Условия" and "График" rows (`vacancy-header-terms`,
`vacancy-header-schedule`); the older `data-qa` fields are a fallback for saved pages. Premium
vacancies may sit on top regardless of the date, so the date does not end the paging: a page
without new cards does; keep the feed short with the site's `period` (days). Vacancies older than
`max_age` are remembered in the cursor so they are not reopened.
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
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
from vacancy_aggregator.connectors.web_inputs import card_from_input, web_inputs, with_inputs
from vacancy_aggregator.fields import seniority_from_title, skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://hh.ru"
MAX_PAGES = 25  # per preset, 20 cards each (the layout used to show 50)
# The API calls it `period`, the site `search_period`; config uses the API name.
PARAM_ALIASES = {"period": "search_period"}
# Set by the collector itself or analytics: dropped when a pasted search URL is parsed.
SERVICE_PARAMS = ("order_by", "page", "hhtmFrom", "hhtmFromLabel")

# Selectors in one place: the layout is what breaks first.
CARD = "[data-qa~='vacancy-serp__vacancy']"
CARD_TITLE = "[data-qa='serp-item__title']"
NEXT_PAGE = "[data-qa='pager-next']"
POPUP_BUTTONS = ("Понятно", "Да, верно")  # cookies, region
_ID_RE = re.compile(r"/vacancy/(\d+)")

_WORK_FORMAT = {"удал": "remote", "гибрид": "hybrid", "на месте работодателя": "office",
                "офис": "office"}  # fmt: skip
_EMPLOYMENT = {"неполная": "part", "полная": "full", "частичная": "part", "проект": "project",
               "стажировка": "internship", "подработка": "part"}  # fmt: skip
_LD_EMPLOYMENT = {"FULL_TIME": "full", "PART_TIME": "part", "CONTRACTOR": "project",
                  "TEMPORARY": "project", "INTERN": "internship"}  # fmt: skip
_CURRENCY = {"₽": "RUB", "$": "USD", "€": "EUR", "₸": "KZT", "Br": "BYN", "₴": "UAH",
             "сум": "UZS", "₾": "GEL", "֏": "AMD", "₼": "AZN", "сом": "KGS"}  # fmt: skip
_PERIOD = {"месяц": "month", "год": "year", "час": "hour"}
_CURRENCY_RE = re.compile(r"(?P<cur>₽|\$|€|₸|Br|₴|сум|₾|֏|₼|сом)")
_AMOUNT_RE = re.compile(r"(?P<from>\d[\d\s]*?)(?:\s*(?:до|[-–—])\s*(?P<to>\d[\d\s]*?))?\s*$")


_VACANCY_PATH_RE = re.compile(r"^/vacancy/(\d+)/?$")


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to an hh vacancy page (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = _VACANCY_PATH_RE.match(parts.path) if parts else None
    return (m.group(1), f"{BASE}/vacancy/{m.group(1)}") if m else None


def search_url(params: dict[str, Any], page: int = 0) -> str:
    """Search page of one preset: every param as is (lists repeated), newest first."""
    query: dict[str, Any] = {"order_by": "publication_time"}
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, bool):
            value = str(value).lower()
        query[PARAM_ALIASES.get(key, key)] = value
    if page:
        query["page"] = page
    return f"{BASE}/search/vacancy?{urlencode(query, doseq=True)}"


@dataclass(frozen=True)
class Card:
    external_id: str
    title: str
    html: str = field(default="", compare=False, repr=False)  # the node (spec 028 §3.5)


def parse_cards(html: str) -> list[Card]:
    cards = []
    for node in LexborHTMLParser(html).css(CARD):
        title = node.css_first(CARD_TITLE)
        m = _ID_RE.search(title.attributes.get("href") or "") if title else None
        if title and m:
            cards.append(Card(m.group(1), title.text().strip(), node.html or ""))
    return list({c.external_id: c for c in cards}.values())


def _qa(tree: LexborHTMLParser, name: str) -> str | None:
    node = tree.css_first(f"[data-qa='{name}']")
    return re.sub(r"\s+", " ", node.text(separator=" ")).strip() if node else None


def _after_colon(text: str | None) -> str:
    return text.split(":", 1)[1].strip() if text and ":" in text else (text or "")


def _header_parts(tree: LexborHTMLParser, name: str) -> list[str]:
    """Items of a Magritte header row: `Полная занятость · График 5 / 2 · Рабочие часы 8`."""
    node = tree.css_first(f"[data-qa='{name}'] p")
    if node is None:
        return []
    text = re.sub(r"\s+", " ", node.text(separator=" ")).strip()
    return [part.strip() for part in text.split("·") if part.strip()]


def parse_salary(text: str | None) -> dict[str, Any]:
    """`от 400 000 ₽ за месяц, на руки`, `2 500 – 4 000 Br`, `200 000 ₽`."""
    if not text:
        return {}
    text = re.sub(r"\s+", " ", text.replace("\u00a0", " ").replace("\u2009", " ")).strip()
    currency = _CURRENCY_RE.search(text)
    amount = _AMOUNT_RE.search(text[: currency.start()]) if currency else None
    if currency is None or amount is None:
        return {}
    number = lambda s: int(re.sub(r"\s", "", s)) if s else None  # noqa: E731
    before = text[: amount.start()].lower().strip()
    low, high = number(amount["from"]), number(amount["to"])
    salary_from: int | None
    salary_to: int | None
    if high is not None:
        salary_from, salary_to = low, high
    elif before.endswith("до"):
        salary_from, salary_to = None, low
    elif before.endswith("от"):
        salary_from, salary_to = low, None
    else:  # one amount without "от/до": a fixed salary
        salary_from, salary_to = low, low
    period = next((p for word, p in _PERIOD.items() if f"за {word}" in text.lower()), "month")
    gross = True if "до вычета" in text else False if "на руки" in text else None
    return {
        "salary_from": salary_from,
        "salary_to": salary_to,
        "salary_currency": _CURRENCY.get(currency["cur"], currency["cur"]),
        "salary_period": period,
        "salary_gross": gross,
    }


def _experience_min(text: str) -> int | None:
    """`более 6 лет` -> 6, `1–3 года` -> 1, `не требуется` -> 0."""
    text = text.lower()
    if "не требуется" in text or "без опыта" in text:
        return 0
    m = re.search(r"\d+", text)
    return int(m.group()) if m else None


def _employment(text: str) -> str | None:
    """`Полная занятость` -> full, `Проект или разовое задание` -> project."""
    low = text.lower()
    return next((value for word, value in _EMPLOYMENT.items() if word in low), None)


def _header_fields(tree: LexborHTMLParser) -> dict[str, str | None]:
    """Terms and schedule of the Magritte vacancy header (spec 035 §3.2)."""
    schedule = _header_parts(tree, "vacancy-header-schedule")
    terms = _header_parts(tree, "vacancy-header-terms")
    experience = next((p for p in terms if p.lower().startswith("опыт")), None)
    formats = [p for p in terms if any(word in p.lower() for word in _WORK_FORMAT)]
    hiring = [p for p in terms if p != experience and p not in formats]
    schedule_value = next((p for p in schedule if p.lower().startswith("график ")), None)
    working_hours = next((p for p in schedule if p.lower().startswith("рабочие часы ")), None)
    return {
        "experience": experience.removeprefix("Опыт ").strip() if experience else None,
        "employment": next((p for p in schedule if _employment(p)), None),
        "work_formats": ", ".join(formats) or None,
        "schedule": schedule_value.removeprefix("График ").strip() if schedule_value else None,
        "working_hours": (
            working_hours.removeprefix("Рабочие часы ").strip() if working_hours else None
        ),
        "hiring_formats": ", ".join(hiring) or None,
    }


def _job_posting(tree: LexborHTMLParser) -> dict[str, Any]:
    for node in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def parse_detail(html: str) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one."""
    tree = LexborHTMLParser(html)
    title = _qa(tree, "vacancy-title")
    if not title:
        return None
    description = tree.css_first("[data-qa='vacancy-description']")
    header = _header_fields(tree)
    return {
        "title": title,
        "posting": _job_posting(tree),
        "company": _qa(tree, "vacancy-company-name"),
        "salary": _qa(tree, "vacancy-salary"),
        "experience": header["experience"] or _after_colon(_qa(tree, "work-experience-text")),
        "employment": header["employment"] or _qa(tree, "common-employment-text") or "",
        "work_formats": header["work_formats"] or _after_colon(_qa(tree, "work-formats-text")),
        "schedule": header["schedule"]
        or _after_colon(_qa(tree, "work-schedule-by-days-text"))
        or None,
        "working_hours": header["working_hours"]
        or _after_colon(_qa(tree, "working-hours-text"))
        or None,
        "hiring_formats": header["hiring_formats"]
        or _after_colon(_qa(tree, "vacancy-hiring-formats"))
        or None,
        "address": _qa(tree, "vacancy-view-raw-address"),
        "skills": [n.text().strip() for n in tree.css("[data-qa='skills-element']")],
        "description_html": description.html if description else None,
        "archived": tree.css_first("[data-qa='vacancy-archive-description']") is not None,
    }


def _published(posting: dict[str, Any]) -> datetime | None:
    value = posting.get("datePosted")
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _country(value: Any) -> str | None:
    """`addressCountry`: a code, or a `Country` object with it as the name."""
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() or None if isinstance(value, str) else None


def to_vacancy(card: Card, detail: dict[str, Any]) -> NormalizedVacancy:
    posting = detail["posting"]
    title = detail["title"] or card.title or "(без заголовка)"
    address = (posting.get("jobLocation") or {}).get("address") or {}
    place = address.get("addressLocality")
    formats = [f for word, f in _WORK_FORMAT.items() if word in detail["work_formats"].lower()]
    employment = next(
        (e for word, e in _EMPLOYMENT.items() if word in detail["employment"].lower()), None
    )
    ld_type = posting.get("employmentType")
    if employment is None and isinstance(ld_type, str):
        employment = _LD_EMPLOYMENT.get(ld_type)
    metadata: dict[str, Any] = {
        "company": detail["company"] or (posting.get("hiringOrganization") or {}).get("name"),
        **parse_salary(detail["salary"]),
        "location": [place] if place else None,
        # An ISO code of the country (spec 022 §3.1 p.2).
        "hh.country": _country(address.get("addressCountry")),
        "work_format": list(dict.fromkeys(formats)) or None,
        "employment": employment,
        "experience_min": _experience_min(detail["experience"]) if detail["experience"] else None,
        "seniority": seniority_from_title(title),
        "skills": skill_list(detail["skills"]),
        "hh.experience": detail["experience"] or None,
        "hh.schedule": detail["schedule"],
        "hh.working_hours": detail["working_hours"],
        "hh.hiring_formats": detail["hiring_formats"],
        "hh.address": detail["address"],
    }
    html = posting.get("description") or detail["description_html"]
    return NormalizedVacancy(
        external_id=card.external_id,
        title=title,
        url=f"{BASE}/vacancy/{card.external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=_published(posting),
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={k: v for k, v in detail.items() if k not in ("posting", "description_html")},
        is_archived=detail["archived"],
    )


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"])
    card = card_from_input(Card, inputs, parse_cards)
    if detail is None or card is None:
        return None
    return with_inputs(to_vacancy(card, detail), inputs)


class HhFeedScraper:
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
        ctx, seen, page = self._ctx, self._seen, self._page

        for page_no in self._pages:
            html = await page.content()
            self._recorder.save_page(f"search-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html)
            if not cards:
                if page_no or "не найден" in html.lower():
                    self.stop_reason = StopReason.NO_CARDS
                    return
                await check_not_blocked(page, "hh")
                raise ConnectorError(
                    "hh: на странице поиска нет вакансий — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                vid = card.external_id
                if vid in seen or vid in self._old:
                    continue
                visit = await ctx.visit(vid, card.title, None)
                if visit is Visit.KNOWN:
                    continue
                fresh += 1  # new: the page is not caught up yet
                seen.add(vid)
                vacancy = await self._open(card)
                if vacancy.published_at and vacancy.published_at < ctx.since:
                    self._old.add(vid, vacancy.published_at)
                    continue
                yield vacancy
                if len(seen) >= ctx.max_items:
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
        """Click the title: hh opens the vacancy in a new tab; read it and close the tab."""

        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, f"{BASE}/vacancy/{card.external_id}", msg, err
            )

        await pause()
        title = page.locator(f"{CARD_TITLE}[href*='/vacancy/{card.external_id}']").first
        try:
            async with page.context.expect_page(timeout=20_000) as new_tab:
                await click(page, title)
            tab = await new_tab.value
        except Exception as exc:
            return partial("can't open vacancy page", exc)
        try:
            await tab.locator("[data-qa='vacancy-title']").wait_for(timeout=20_000)
            html = await tab.content()
            self._recorder.save_page(f"vacancy-{card.external_id}.html", html)
            vacancy = from_inputs(web_inputs("hh", card.external_id, html, card))
            if vacancy is None:
                await check_not_blocked(tab, "hh")
                return partial("page has no vacancy data", None)
            await read_pause(len(vacancy.description_text or ""))
            return vacancy
        except Exception as exc:
            if isinstance(exc, ConnectorError):
                raise
            return partial("unexpected error", exc)
        finally:
            await tab.close()
            await page.bring_to_front()

    async def _next_page(self, cards: list[Card]) -> bool:
        button = self._page.locator(NEXT_PAGE)
        if not await button.count():
            self._ctx.log.info("No 'next page' button found")
            return False
        await pause()
        self._ctx.log.info("Clicking the 'next page' button")
        await click(self._page, button.first)
        first = cards[0].external_id
        await self._page.wait_for_function(
            f"""() => {{
                const a = document.querySelector("{CARD} {CARD_TITLE}");
                return a && !a.getAttribute('href').includes('/vacancy/{first}');
            }}""",
            timeout=30_000,
        )
        return True


class HhConnector(Connector):
    platform: ClassVar[str] = "hh"

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy]:
        recorder = Recorder(ctx)
        old = OldIds(ctx.cursor, ctx.since)
        seen: set[str] = set()
        async with browser_context(ctx, proxy=ctx.env.hh_proxy_url) as page:
            for preset_no, params in enumerate(source_as(ctx, WebSource).search_params()):
                if len(seen) >= ctx.max_items:
                    break
                if preset_no:
                    await pause()
                await open_start(page, search_url(params), site="hh")
                await self._answer_popups(page)
                feed = HhFeedScraper(ctx, page, recorder, seen, old, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

        ctx.set_cursor({"old": old.dump()})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        async with browser_context(ctx, proxy=ctx.env.hh_proxy_url) as page:
            response = await open_start(page, f"{BASE}/vacancy/{vacancy.external_id}", site="hh")
            html = await page.content()
        card = Card(vacancy.external_id, vacancy.title)
        item = from_inputs(web_inputs("hh", card.external_id, html, card))
        if item is None and response is not None and response.status in (404, 410):
            raise GoneError(f"hh: вакансия {vacancy.external_id} — HTTP {response.status}")
        return item

    async def _answer_popups(self, page: Page) -> None:
        for text in POPUP_BUTTONS:
            button = page.get_by_role("button", name=text, exact=True)
            if await button.count() and await button.first.is_visible():
                await click(page, button.first)
