"""talanto.work (plan §4.4, spec 003 §4-§5).

Like a person in a browser: open the search page of a preset (`/?<params>`, e.g. `q: python`),
Ctrl+click each new card — the vacancy page `/jobs/<uuid>` opens in a new tab — read it, close
the tab, turn pages with the "next page" arrow of the pagination.

The feed is sorted by when talanto picked a vacancy up, while its date ("7 дн. назад", on the
vacancy page only) is the original publication: old vacancies keep appearing on top, so the date
cannot end the paging. Paging stops at a page without new cards or after `MAX_PAGES`; vacancies
older than `max_age` are skipped and remembered in the cursor so they are not reopened. Use the
site's own filter to keep the feed short, e.g. `params: {period: week}` (day, week, month...).
The vacancy page has the company, the facts grid (`dl > div[data-fact]`: salary, format with
employment, level, where — "—" when empty), skills and the description; no JSON-LD. The facts
are joined into one line "Удалённо · Полная · Senior · Россия" (`talanto.meta`). (The previous
connector read the site's JSON API and saw a single item: the site changed what it loads —
2026-10-27. The cards and the vacancy page were redesigned on 2026-11-01.)
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import urlencode

from patchright.async_api import Page
from patchright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser, LexborNode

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
from vacancy_aggregator.connectors.web_inputs import fetched_at, web_inputs
from vacancy_aggregator.fields import skill_list
from vacancy_aggregator.utils import Range
from vacancy_aggregator.vacancy import WebInputs

BASE = "https://talanto.work"
MAX_PAGES = 10  # per preset, 24 cards each

# Selectors in one place: the layout is what breaks first.
CARD_LINK = "article h3 a[href^='/jobs/']"  # the article also links to the company
NEXT_PAGE = "nav[aria-label='Пагинация'] button[aria-label='Следующая страница']"
_UUID_RE = re.compile(r"/jobs/([0-9a-f-]{36})")

_AGO_RE = re.compile(r"(\d+)\s*(мин|ч|час|дн|д|нед|мес|г|лет)\w*\.?\s+назад", re.I)
_AGO_UNITS = {"мин": 60, "ч": 3600, "час": 3600, "дн": 86400, "д": 86400, "нед": 7 * 86400,
              "мес": 30 * 86400, "г": 365 * 86400, "лет": 365 * 86400}  # fmt: skip
_EMPLOYMENT = {"полная": "full", "частичная": "part", "проектная": "project",
               "проект": "project", "контракт": "project", "стажировка": "internship"}  # fmt: skip
_SENIORITY = {"intern": "intern", "junior": "junior", "middle": "middle", "senior": "senior",
              "lead": "lead"}  # fmt: skip
_WORK_FORMAT = {"удалённо": "remote", "удаленно": "remote", "remote": "remote", "гибрид": "hybrid",
                "офис": "office"}  # fmt: skip
_CURRENCY = {"$": "USD", "€": "EUR", "₽": "RUB", "£": "GBP", "₸": "KZT", "Br": "BYN"}
_SALARY_RE = re.compile(
    r"(?:(?P<pre>от|до)\s*)?(?P<a>\d[\d\s]*)(?:\s*[–-]\s*(?P<b>\d[\d\s]*))?"
    r"\s*(?P<cur>[$€₽£₸]|Br|[A-Z]{3}\b)",
    re.I,
)


def parse_ago(text: str, now: datetime) -> datetime | None:
    """`7 дн. назад`, `3 ч. назад`, `15 мин. назад`, `вчера`, `только что` -> datetime."""
    text = text.strip().lower()
    if "только что" in text or text == "сейчас":
        return now
    if "вчера" in text:
        return now - timedelta(days=1)
    m = _AGO_RE.search(text)
    if not m:
        return None
    return now - timedelta(seconds=int(m[1]) * _AGO_UNITS[m[2].lower()])


def parse_salary(text: str) -> dict[str, Any]:
    """`2 975 – 3 967$`, `от 2 318$`, `До 220 000 ₽`, `33 333 – 50 000 INR` -> monthly fields."""
    m = _SALARY_RE.search(text.replace(" ", " ").replace(" ", " "))
    if not m:
        return {}
    a = int(re.sub(r"\s", "", m["a"]))
    b = int(re.sub(r"\s", "", m["b"])) if m["b"] else None
    low, high = (None, a) if (m["pre"] or "").lower() == "до" else (a, b)
    return {
        "salary_from": low,
        "salary_to": high,
        "salary_currency": _CURRENCY.get(m["cur"], m["cur"].upper()),
        "salary_period": "month",
    }


@dataclass(frozen=True)
class Card:
    external_id: str
    path: str
    title: str


def parse_cards(html: str) -> list[Card]:
    cards = []
    for link in LexborHTMLParser(html).css(CARD_LINK):
        href = link.attributes.get("href") or ""
        m = _UUID_RE.search(href)
        if m:
            cards.append(Card(m.group(1), href, link.text(strip=True)))
    return list({c.external_id: c for c in cards}.values())


def _meta(line: str) -> dict[str, Any]:
    """`Полная · Middle · Офис · Новосибирск +1` -> employment, seniority, format, location."""
    out: dict[str, Any] = {"location": []}
    for part in (p.strip() for p in re.split(r"[·•]", line) if p.strip()):
        part = re.sub(r"\s*\+\d+$", "", part)
        low = part.lower()
        if part in out["location"] or _WORK_FORMAT.get(low) in out.get("work_format", ()):
            continue  # "where" repeats the format: "Удалённо · Полная · Удалённо"
        if low in _EMPLOYMENT:
            out["employment"] = _EMPLOYMENT[low]
        elif low in _SENIORITY:
            out["seniority"] = _SENIORITY[low]
        elif low in _WORK_FORMAT:
            out.setdefault("work_format", []).append(_WORK_FORMAT[low])
        else:
            out["location"].append(part)
    return out


def parse_detail(html: str, now: datetime) -> dict[str, Any] | None:
    """The vacancy page; None if it is not one.

    A closed vacancy (HTTP 410) is a different page: h1 "Вакансия закрыта", the title in h2, no
    `job-title` section — None, so the run marks the vacancy archived and keeps its data.
    """
    tree = LexborHTMLParser(html)
    # <section aria-labelledby="job-title"><div><div>company</div><h1/><div>published</div></div>
    #   <dl><div data-fact="salary"><dt/><dd>…</dd>…</div>…</dl><div>…<ul><li><a>skill…
    header: LexborNode | None = tree.css_first("section[aria-labelledby='job-title']")
    title = header.css_first("h1") if header is not None else None
    if header is None or title is None:
        return None
    published_node = header.css_first("[data-testid='job-published']")
    published = parse_ago(published_node.text(), now) if published_node is not None else None
    company = None
    if title.prev is not None:
        names = [s.text().strip() for s in title.prev.css("span:not([aria-hidden]), a")]
        company = next((n for n in names if n), None)
    facts: dict[str, list[str]] = {}
    for fact in header.css("dl > div[data-fact]"):
        values = [_clean(dd.text(separator=" ")) for dd in fact.css("dd")]
        facts[fact.attributes.get("data-fact") or ""] = [v for v in values if v.strip("—– ")]
    meta = [v for key in ("format", "level", "where") for v in facts.get(key, [])]
    salary = next(iter(facts.get("salary") or []), None)
    skills = [_clean(li.text()) for li in header.css("ul > li")]
    # After the heading comes a nav of the description's sections ("Обязанности 4 …").
    description = tree.css_first("[data-job-description]")
    if description is None:
        heading = next((h for h in tree.css("h2") if h.text().strip() == "Описание вакансии"), None)
        description = heading.next if heading is not None else None
    return {
        "title": _clean(title.text()),
        "company": company,
        "published_at": published,
        "meta": " · ".join(meta),
        "skills": [s for s in skills if s],
        "salary": salary,
        "description_html": description.html if description is not None else None,
    }


def _clean(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def to_vacancy(card: Card, detail: dict[str, Any]) -> NormalizedVacancy:
    meta = _meta(detail["meta"])
    company = detail["company"]
    metadata: dict[str, Any] = {
        # Locked (premium) vacancies come with a masked company: "•••••".
        "company": company if company and company.strip("•· ") else None,
        "location": meta["location"] or None,
        "work_format": meta.get("work_format"),
        "seniority": meta.get("seniority"),
        "employment": meta.get("employment"),
        **parse_salary(detail["salary"] or ""),
        "skills": skill_list(detail["skills"]),
        "talanto.meta": detail["meta"] or None,
    }
    html = detail["description_html"]
    return NormalizedVacancy(
        external_id=card.external_id,
        title=detail["title"] or "(без заголовка)",
        url=f"{BASE}/jobs/{card.external_id}",
        description_text=html_to_text(html) or None,
        description_html=html,
        published_at=detail["published_at"],
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={"meta": detail["meta"], "salary": detail["salary"]},
    )


def vacancy_ref(url: str) -> tuple[str, str] | None:
    """(external_id, canonical URL) of a link to a talanto vacancy page (spec 005 §3)."""
    parts = on_site(url, BASE)
    m = re.fullmatch(r"/jobs/([0-9a-f-]{36})/?", parts.path) if parts else None
    return (m.group(1), f"{BASE}/jobs/{m.group(1)}") if m else None


def search_url(params: dict[str, Any]) -> str:
    return f"{BASE}/?{urlencode(params, doseq=True)}" if params else f"{BASE}/"


def from_inputs(inputs: WebInputs) -> NormalizedVacancy | None:
    """The vacancy from its input data (spec 028 §3.5); None if the page is not a vacancy."""
    detail = parse_detail(inputs["detail"], fetched_at(inputs))
    if detail is None:
        return None
    item = to_vacancy(Card(inputs["external_id"], "", ""), detail)
    item.inputs = inputs
    return item


class TalantoFeedScraper:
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
        page = self._page

        for page_no in self._pages:
            html = await page.content()
            self._recorder.save_page(f"list-p{self._preset_no}-{page_no}.html", html)
            cards = parse_cards(html)
            if not cards:
                if page_no or "не найден" in html.lower():  # "Вакансии не найдены"
                    self.stop_reason = StopReason.NO_CARDS
                    return
                await check_not_blocked(page, "talanto")
                raise ConnectorError(
                    "talanto: на странице поиска нет карточек вакансий — возможно, изменился сайт"
                )

            fresh = 0
            for card in cards:
                vid = card.external_id
                if vid in self._seen or vid in self._old:
                    continue
                visit = await self._ctx.visit(vid, card.title, None)
                if visit is Visit.KNOWN:
                    continue
                fresh += 1  # new: the page is not caught up yet
                self._seen.add(vid)
                vacancy = await self._open(card)
                if vacancy.published_at and vacancy.published_at < self._ctx.since:
                    self._old.add(vid, vacancy.published_at)
                    continue
                yield vacancy
                if len(self._seen) >= self._ctx.max_items:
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
        """Ctrl+click the card's title: the vacancy opens in a new tab; read it and close the tab.

        The title is the card's link (the company in the card links to a search by company).
        """
        page = self._page

        def partial(msg: str, err: Exception | None) -> NormalizedVacancy:
            return self._ctx.partial_vacancy(
                card.external_id, card.title, f"{BASE}/jobs/{card.external_id}", msg, err
            )

        await pause()
        link = page.locator(f'{CARD_LINK}[href="{card.path}"]')
        if not await link.count():
            return partial("vacancy is no longer in the feed", None)
        try:
            async with vacancy_tab(page, link.first) as tab:
                try:
                    await tab.locator("h1").first.wait_for(timeout=20_000)
                except PlaywrightTimeout as exc:
                    await check_not_blocked(tab, "talanto")
                    return partial("no title", exc)
                html = await tab.content()
                self._recorder.save_page(f"detail-{card.external_id}.html", html)
                vacancy = from_inputs(web_inputs("talanto", card.external_id, html))
                if vacancy is None:
                    await check_not_blocked(tab, "talanto")
                    return partial("no details on a page", None)
                await read_pause(len(vacancy.description_text or ""))
                return vacancy
        except PlaywrightTimeout as exc:
            return partial("vacancy did not open", exc)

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
                const a = document.querySelector("{CARD_LINK}");
                return a && a.getAttribute('href') !== {cards[0].path!r};
            }}""",
            timeout=20_000,
        )
        return True


class TalantoConnector(Connector):
    platform: ClassVar[str] = "talanto"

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
                await open_start(page, search_url(params), site="talanto")

                feed = TalantoFeedScraper(ctx, page, recorder, seen, old, preset_no)
                async for vacancy in feed:
                    yield vacancy
                if feed.stop_reason:
                    ctx.log.info(
                        "Parsing stopped on page %s. Reason: %s", feed.page_no, feed.stop_reason
                    )

        ctx.set_cursor({"old": old.dump()})

    async def fetch_one(self, ctx: RunContext, vacancy: StoredVacancy) -> NormalizedVacancy | None:
        url = vacancy.url or f"{BASE}/jobs/{vacancy.external_id}"
        async with browser_context(ctx) as page:
            response = await open_start(page, url, site="talanto")
            html = await page.content()
        if response is not None and response.status == 410:
            # A closed vacancy page: the platform's definitive answer (spec 036 §5.1).
            raise GoneError(f"talanto: вакансия {vacancy.external_id} закрыта (HTTP 410)")
        return from_inputs(web_inputs("talanto", vacancy.external_id, html))
