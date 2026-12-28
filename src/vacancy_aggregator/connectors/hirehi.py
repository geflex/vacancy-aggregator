"""hirehi.ru (spec 035 §4).

HireHi is an IT/digital job board that renders its pages on the server. Like a person in a
browser: open the catalogue page of a profession (`/vacancies/python`, the feed is newest first),
Ctrl+click the title of each new card — the vacancy opens in a new tab — read it, close the tab,
turn pages with the "Вперёд" link of the pagination.

`robots.txt` disallows `?search=` and `?sort=`, so the connector uses catalogue pages and their
filters only. Every card has an exact publication date; the first card older than `max_age` ends
the preset. The vacancy page carries a JSON-LD `JobPosting` (date, description, salary,
employment, experience), visible props (`грейд`, `формат`, `страна`, `язык`), skills and the
company. A removed vacancy answers 404 or a page without vacancy data: for us it is archived.
"""

import contextlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from typing import Any, ClassVar
from urllib.parse import quote, urlencode, urljoin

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
from vacancy_aggregator.connectors.pagedata import job_posting, ld_employment, ld_salary
from vacancy_aggregator.connectors.web_inputs import card_from_input, web_inputs, with_inputs
from vacancy_aggregator.fields import ENGLISH_LEVELS, skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://hirehi.ru"
SERVICE_PARAMS = ("page",)  # set by the collector: dropped from a pasted search URL
MAX_PAGES = 20  # per preset, 51 cards each

CARD = "a.job-card[data-id]"
CARD_TITLE = ".job-title"
NEXT_PAGE = "a.listing-pagination__link--next"
TITLE = "h1.vacancy-title"
_ID_RE = re.compile(r"-(\d+)/?$")
_SENIORITY = {
    "intern": "intern",
    "junior": "junior",
    "middle": "middle",
    "senior": "senior",
    "lead": "lead",
    "head": "lead",
    "c-level": "lead",
    "c_level": "lead",
}
_WORK_FORMAT = {"удал": "remote", "гибрид": "hybrid", "офис": "office"}
_CURRENCY = {"₽": "RUB", "$": "USD", "€": "EUR", "₸": "KZT", "Br": "BYN", "₴": "UAH"}
_NUMBER_RE = re.compile(r"\d[\d\s]*")
_SKIP_PARTS = ("навыки", "компания")


@dataclass(frozen=True)
class Card:
    external_id: str
    href: str
    title: str
    published_at: datetime | None = None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


def _date(value: str | None) -> datetime | None:
    """A date of HireHi: `data-date` has `Z`; JSON-LD omits the zone but is UTC too."""
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    if parsed is None:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC)


def parse_cards(html: str) -> list[Card]:
    """Cards of the feed in order, each once (promoted cards repeat feed vacancies)."""
    cards: dict[str, Card] = {}
    for node in LexborHTMLParser(html).css(CARD):
        vid = node.attributes.get("data-id") or ""
        href = node.attributes.get("href") or ""
        title = node.css_first(CARD_TITLE)
        date = node.css_first(".job-published-date")
        if not vid.isdigit() or not href or title is None:
            continue
        cards.setdefault(
            vid,
            Card(
                vid,
                href,
                _clean(title.text()),
                _date(date.attributes.get("data-date")) if date else None,
            ),
        )
    return list(cards.values())


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a HireHi vacancy link (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = _ID_RE.search(parts.path) if parts else None
    if m is None or not parts or not parts.path.startswith("/"):
        return None
    return m.group(1), f"{BASE}{parts.path.rstrip('/')}"


def path_params(parts) -> dict[str, Any]:
    """Search params encoded in the catalogue path: `/vacancies/python` -> `profession`."""
    m = re.fullmatch(r"/vacancies/([a-z0-9-]+)/?", parts.path, re.I)
    return {"profession": m.group(1)} if m else {}


def search_url(params: dict[str, Any], page: int = 0) -> str:
    """Catalogue page of a profession (`/vacancies/<profession>`); no `search`/`sort` (robots)."""
    params = dict(params)
    profession = str(params.pop("profession", "") or "").strip("/ ")
    path = f"{BASE}/vacancies/{quote(profession, safe='')}" if profession else f"{BASE}/"
    query = {
        key: value
        for key, value in params.items()
        if value is not None and key not in ("search", "sort")
    }
    if page:
        query["page"] = page
    return f"{path}?{urlencode(query, doseq=True)}" if query else path


def _props(tree: LexborHTMLParser) -> dict[str, str]:
    props = {}
    for row in tree.css("dl.va-props .va-prop"):
        term, value = row.css_first("dt"), row.css_first("dd")
        if term is not None and value is not None:
            props[_clean(term.text()).lower()] = _clean(value.text(separator=" "))
    return props


def _section(tree: LexborHTMLParser, name: str):
    for section in tree.css("section.va-part"):
        heading = section.css_first(".va-part-title")
        if heading is not None and _clean(heading.text()).lower() == name:
            return section
    return None


def _heading(text: str) -> str:
    """A section label of the page as a heading: `описание` -> `<h3>Описание</h3>`."""
    text = _clean(text)
    return f"<h3>{escape(text[:1].upper() + text[1:])}</h3>" if text else ""


def _english(value: str | None) -> str | None:
    for code in ENGLISH_LEVELS:
        if code != "native" and re.search(rf"\b{code}\b", value or "", re.I):
            return code
    return "native" if value and "native" in value.lower() else None


def _experience(value: Any) -> int | None:
    if isinstance(value, int | float) and value >= 0:
        return int(value / 12)
    if isinstance(value, str):
        m = re.search(r"\d+", value)
        return int(m.group()) if m else None
    return None


def _salary(text: str) -> dict[str, Any]:
    """`~ 461 500 ₽`, `до 389 000 ₽`, `250 000 – 300 000 ₽` -> salary fields."""
    text = _clean(text)
    sign = next((s for s in _CURRENCY if s in text), None)
    if sign is None:
        return {}
    amount = re.search(
        r"(?P<from>\d[\d\s]*?)(?:\s*(?:до|[-–—])\s*(?P<to>\d[\d\s]*?))?\s*$",
        text[: text.rfind(sign)],
    )
    if amount is None:
        return {}
    low = int(re.sub(r"\s", "", amount["from"]))
    high = int(re.sub(r"\s", "", amount["to"])) if amount["to"] else low
    return {
        "salary_from": low,
        "salary_to": high,
        "salary_currency": _CURRENCY[sign],
        "salary_period": "month",
    }


def _address(posting: dict[str, Any]) -> dict[str, Any]:
    place = posting.get("jobLocation") or {}
    if isinstance(place, list):
        place = place[0] if place else {}
    value = place.get("address") if isinstance(place, dict) else None
    return value if isinstance(value, dict) else {}


def _country(posting: dict[str, Any]) -> str | None:
    value = _address(posting).get("addressCountry")
    if value:
        return value.strip()
    requirements = posting.get("applicantLocationRequirements") or {}
    if isinstance(requirements, list):
        requirements = requirements[0] if requirements else {}
    value = requirements.get("name") if isinstance(requirements, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def parse_detail(html: str) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one (a removed vacancy answers 404)."""
    tree = LexborHTMLParser(html)
    title = tree.css_first(TITLE)
    if title is None:
        return None
    posting = job_posting(tree) or {}
    props = _props(tree)
    company = tree.css_first(".vacancy-company-name-text") or tree.css_first(
        ".vacancy-company-name"
    )
    salary_text = tree.css_first("[data-sidebar-field='salary'] .va-pay-value")
    salary = ld_salary(posting)
    if salary and "salary_to" not in salary:
        salary["salary_to"] = salary["salary_from"]
    elif not salary and salary_text is not None:
        salary = _salary(salary_text.text())
    locality = _address(posting).get("addressLocality")
    country = props.get("страна") or _country(posting)
    formats = [
        value for word, value in _WORK_FORMAT.items() if word in props.get("формат", "").lower()
    ]
    if not formats and str(posting.get("jobLocationType") or "").upper() == "TELECOMMUTE":
        formats = ["remote"]
    crumbs = [
        _clean(node.text())
        for node in tree.css(".breadcrumbs-list .breadcrumb-item a")
        if _clean(node.text())
    ]
    category = crumbs[1] if len(crumbs) > 1 else None
    specialization = crumbs[2] if len(crumbs) > 2 else None
    skills_section = _section(tree, "навыки")
    skills = [node.text() for node in skills_section.css(".job-tag")] if skills_section else []
    parts = []
    for section in tree.css("section.va-part"):
        heading = section.css_first(".va-part-title")
        name = _clean(heading.text()) if heading is not None else ""
        if name.lower() in _SKIP_PARTS:
            continue
        body = section.css_first(".va-part-body")
        if body is not None and body.html:
            # The label is a column on the site and is lost without it (spec 035 §4.2, #178).
            parts.append(_heading(name) + body.html)
    description = posting.get("description")
    if not parts and isinstance(description, str) and description.strip():
        parts.append(f"<p>{escape(description)}</p>")
    return {
        "title": _clean(title.text()),
        "company": _clean(company.text()) if company is not None else None,
        "published_at": _date(posting.get("datePosted")),
        "salary": {k: v for k, v in salary.items() if v is not None},
        "salary_approx": bool(salary_text is not None and "~" in salary_text.text()),
        "employment": ld_employment(posting),
        "experience_min": _experience(
            (posting.get("experienceRequirements") or {}).get("monthsOfExperience")
        ),
        "seniority": _SENIORITY.get(props.get("грейд", "").lower()),
        "english_level": _english(props.get("язык")),
        "work_format": list(dict.fromkeys(formats)) or None,
        "location": [locality] if locality else ([country] if country else None),
        "country": country,
        "category": category,
        "specialization": specialization,
        "skills": [s for s in skills if s],
        "url": posting.get("url") if isinstance(posting.get("url"), str) else None,
        "archived": "вакансия в архиве" in _clean(tree.body.text() if tree.body else "").lower(),
        "description_html": "".join(parts) or None,
        "props": props,
        "crumbs": crumbs,
    }


def to_vacancy(external_id: str, detail: dict[str, Any]) -> NormalizedVacancy:
    metadata: dict[str, Any] = {
        "company": detail["company"],
        "location": detail["location"] or None,
        "work_format": detail["work_format"] or None,
        "employment": detail["employment"],
        "experience_min": detail["experience_min"],
        "seniority": detail["seniority"],
        "english_level": detail["english_level"],
        **detail["salary"],
        "skills": skill_list(detail["skills"]),
        "hirehi.country": detail["country"],
        "hirehi.category": detail["category"],
        "hirehi.specialization": [detail["specialization"]] if detail["specialization"] else None,
        "hirehi.salary_approx": True if detail["salary_approx"] else None,
    }
    html = detail["description_html"]
    return NormalizedVacancy(
        external_id=external_id,
        title=detail["title"] or "(без заголовка)",
        url=detail["url"] or f"{BASE}/vacancies/{external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"props": detail["props"], "crumbs": detail["crumbs"]},
        is_archived=detail["archived"],
    )


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"])
    if detail is None:
        return None
    card = card_from_input(Card, inputs, parse_cards) if inputs.get("card") else None
    if card is not None and detail["published_at"] is None:
        detail["published_at"] = card.published_at
    return with_inputs(to_vacancy(inputs["external_id"], detail), inputs)


class HirehiFeedScraper:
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
            with contextlib.suppress(PlaywrightTimeout):
                await page.locator(CARD).first.wait_for(timeout=15_000)
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html)
            if not cards:
                if page_no or "ничего не найдено" in html.lower() or "Найдено 0" in html:
                    self.stop_reason = StopReason.NO_CARDS
                    return
                await check_not_blocked(page, "hirehi")
                raise ConnectorError(
                    "hirehi: на странице каталога нет карточек вакансий — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                vid = card.external_id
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
        """Ctrl+click the card: the vacancy opens in a new tab; read it and close the tab."""
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, urljoin(BASE, card.href), msg, err, card.published_at
            )

        await pause()
        link = page.locator(f'{CARD}[href="{card.href}"]').first
        if not await link.count():
            return partial("vacancy is no longer in the feed", None)
        try:
            async with vacancy_tab(page, link) as tab:
                try:
                    await tab.locator(TITLE).first.wait_for(timeout=20_000)
                except PlaywrightTimeout as exc:
                    await check_not_blocked(tab, "hirehi")
                    return partial("no title", exc)
                html = await tab.content()
                self._recorder.save_page(f"detail-{card.external_id}.html", html)
                vacancy = from_inputs(web_inputs("hirehi", card.external_id, html, card))
                if vacancy is None:
                    await check_not_blocked(tab, "hirehi")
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
                const a = document.querySelector("{CARD}");
                return a && a.getAttribute('href') !== {cards[0].href!r};
            }}""",
            timeout=20_000,
        )
        return True


class HirehiConnector(Connector):
    platform: ClassVar[str] = "hirehi"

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
                await open_start(page, search_url(params), site="hirehi")
                feed = HirehiFeedScraper(ctx, page, recorder, seen, old, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

        ctx.set_cursor({"old": old.dump()})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        if not vacancy.url:
            raise ConnectorError("hirehi: у вакансии нет ссылки для обновления")
        async with browser_context(ctx) as page:
            response = await open_start(page, vacancy.url, site="hirehi")
            html = await page.content()
        item = from_inputs(web_inputs("hirehi", vacancy.external_id, html))
        if item is None and response is not None and response.status in (404, 410):
            raise GoneError(f"hirehi: вакансия {vacancy.external_id} — HTTP {response.status}")
        return item
